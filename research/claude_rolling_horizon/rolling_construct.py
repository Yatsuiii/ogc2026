"""Rolling-horizon CP-SAT construction for the dense/gated instance class.

Every local-move-based method on prob_26/27/37/38/39-scale instances has been
tried and closed on this project, including an EXACT CP-SAT proof that the
engine's converged solution is already optimal over 24-block joint windows
(research/... cross-bay kill-gate) -- local repair of an existing incumbent
has no headroom left there. Two whole-instance CP-SAT CONSTRUCTION attempts
were also tried and failed, but both only used CP-SAT to pick an insertion
ORDER for a downstream greedy placement process (myopic hand-off, not real
lookahead) -- the one mechanism genuinely never built is CP-SAT deciding
PLACEMENT itself, advancing through the instance a window at a time so each
window's bay/position/timing decisions have real joint lookahead instead of
being fixed one block at a time by a greedy scorer.

This module reuses the validated pairwise crane/collision CP-SAT encoding
from cpsat_repair.py (proven correct against the grader's exact Stage-5
chronological replay, including its id-based tie-break at coincident
entry/exit times -- re-deriving that from scratch would risk reintroducing
exactly the kind of subtle crane-ordering bug this project has hit before).
Everything else -- window selection over unplaced blocks in release-time
order, frozen-context pruned to still-active committed blocks, partial-commit
sliding so near-boundary blocks get reconsidered with newly-released blocks,
and a greedy fallback on window timeout -- is a new driver, not used by any
other module in this project.

Contract: construct() always returns a complete {"operations": [...]} dict
(the greedy fallback guarantees this even if every CP-SAT window times out),
which the caller must run through the standard check_feasibility -- this
module makes no feasibility claim beyond "CP-SAT thinks it satisfies the
encoded constraints" for CP-SAT-placed blocks.
"""
from __future__ import annotations

import math
import time

import baseline_greedy as bg
from cpsat_repair import _Cmp, _blk, _gate, _geo_flags, _pair_conds, _HAVE_ORTOOLS, _KEYS
from utils import Bay

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _block_candidates(blocks_data, bid, bay, frozen_blocks, cap):
    """Bay-valid (x, y, orient) placements for block bid, generated the same
    way the project's validated greedy/repair tools do (bg._candidate_positions
    against the blocks currently occupying the bay), with no incumbent hint
    since this constructs from empty."""
    out = []
    seen = set()
    for oi in range(len(blocks_data[bid]["shape"])):
        bb = bg._block_bbox(blocks_data[bid], oi)
        if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key in seen:
                continue
            blk = _blk(blocks_data, bid, px, py, oi)
            if bay.contains_block(blk):
                seen.add(key)
                out.append(key)
            if len(out) >= cap:
                return out
    return out


def _greedy_place(prob_info, bays, committed, bid):
    """Last-resort fallback, same pattern as _order_decoder.py's _fallback:
    place bid in the bottom-left corner of the first bay/orientation it
    geometrically fits, at the earliest time after every block currently
    committed to that bay has exited -- trivially feasible by construction
    against COMMITTED blocks (nothing else occupies that bay after that
    instant), used only when a window's CP-SAT solve can't produce any
    solution in its time budget.

    The corner position itself still needs an explicit bay.contains_block
    check, not just a raw width/height compare: ceil(-bb[0])/ceil(-bb[1])
    round UP, so for a block whose local bbox has non-integer coordinates
    the rounded corner position can land fractionally outside the bay even
    though the block's raw dimensions fit -- caught directly by check_feasibility
    Stage 2 (block exceeds bay boundary) the one time this path went untested
    at scale."""
    blocks_data = prob_info["blocks"]
    bd = blocks_data[bid]
    rel, proc = bd["release_time"], bd["processing_time"]
    exit_by_bay: dict[int, int] = {}
    for a in committed.values():
        j = a["bay_id"]
        exit_by_bay[j] = max(exit_by_bay.get(j, 0), a["exit"])
    for oi in range(len(bd["shape"])):
        bb = bg._block_bbox(bd, oi)
        x, y = int(math.ceil(-bb[0])), int(math.ceil(-bb[1]))
        for j, bay in enumerate(bays):
            if not bay.contains_block(_blk(blocks_data, bid, x, y, oi)):
                continue
            entry = max(int(rel), int(exit_by_bay.get(j, 0)))
            return {"block_id": bid, "bay_id": j, "x": x, "y": y, "orient_idx": oi,
                   "entry": entry, "exit": entry + int(proc)}
    raise RuntimeError(f"block {bid} fits in no bay/orientation -- instance-invalid")


def _active_frozen(committed, blocks_data, min_entry, nb):
    """Committed blocks whose exit could still overlap the window's earliest
    possible entry -- anything that has already exited before that instant
    can never conflict (once a block exits it never re-enters), so this
    prunes the frozen-context set to only what's still temporally relevant,
    keeping later windows' pairwise-gate cost from growing with total
    instance size."""
    by_bay = [[] for _ in range(nb)]
    for bid, a in committed.items():
        if a["exit"] <= min_entry:
            continue
        blk = _blk(blocks_data, bid, a["x"], a["y"], a["orient_idx"])
        by_bay[a["bay_id"]].append((bid, blk, a["entry"], a["exit"]))
    return by_bay


def _window_candidates(blocks_data, bays, pending, frozen_by_bay, cands_per_bay):
    cand = {}
    for b in pending:
        cand[b] = {}
        for j, bay in enumerate(bays):
            frozen_blocks = [f[1] for f in frozen_by_bay[j]]
            cand[b][j] = _block_candidates(blocks_data, b, bay, frozen_blocks, cands_per_bay)
    return cand


def _window_horizon(blocks_data, committed, pending):
    horizon = max((a["exit"] for a in committed.values()), default=0)
    horizon = max(horizon, max(blocks_data[b]["due_date"] for b in pending))
    return horizon + 2 * max(blocks_data[b]["processing_time"] for b in pending)


def _commit_window(committed, pending, sol, commit_frac):
    """Commit the earliest-entering commit_frac share of a solved window;
    the rest stay pending so they're reconsidered alongside newly-released
    blocks instead of being locked in by the window's arbitrary edge."""
    by_entry = sorted(pending, key=lambda b: sol[b]["entry"])
    n_commit = max(1, int(len(by_entry) * commit_frac))
    for b in by_entry[:n_commit]:
        committed[b] = sol[b]
    return by_entry[n_commit:]


def _fill_pending(order, idx, pending, window, n):
    while len(pending) < window and idx < n:
        pending.append(order[idx])
        idx += 1
    return idx


def _run_window(prob_info, bays, blocks_data, committed, pending, window_deadline,
                w1, w3, cands_per_bay, commit_frac):
    """Solve one window (or fall back to greedy for the whole batch on a CP-
    SAT timeout/no-solution); mutates `committed` in place. Returns the new
    pending list.

    `window_deadline` bounds the WHOLE round (Python-side candidate
    generation + pairwise-gate model building + the CP-SAT solve itself),
    not just the solve -- gate building is pure Python (Shapely calls per
    candidate pair) and is NOT counted against solver.max_time_in_seconds,
    so sizing the solver's own time slice off a duration computed before
    model building silently overruns the real budget once frozen-context
    pairs accumulate in later windows."""
    nb = len(bays)
    min_entry = min(blocks_data[b]["release_time"] for b in pending)
    frozen_by_bay = _active_frozen(committed, blocks_data, min_entry, nb)
    cand = _window_candidates(blocks_data, bays, pending, frozen_by_bay, cands_per_bay)
    horizon = _window_horizon(blocks_data, committed, pending)

    cpsat_t = max(0.5, window_deadline - time.monotonic())
    sol = (_solve_window(blocks_data, bays, pending, frozen_by_bay, cand,
                         horizon, cpsat_t, w1, w3) if _HAVE_ORTOOLS else None)
    if sol is None:
        for b in pending:
            committed[b] = _greedy_place(prob_info, bays, committed, b)
        return []
    return _commit_window(committed, pending, sol, commit_frac)


def _window_deadline(remain, n, n_committed, n_pending, per_window_t, greedy_floor_t):
    windows_left = max(1.0, (n - n_committed) / max(1, n_pending))
    slice_t = per_window_t or max(3.0, remain / max(2.0, windows_left))
    slice_t = min(slice_t, remain - greedy_floor_t)
    return time.monotonic() + slice_t


def _add_window_vars(model, blocks_data, window, cand, nb, horizon):
    """Pick/entry/exit vars for a window. Returns None if any block has no
    candidate anywhere (caller falls back to greedy for the whole batch)."""
    pick, ent, ex = {}, {}, {}
    for b in window:
        opts = []
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                v = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                pick[b, j, ci] = v
                opts.append(v)
        if not opts:
            return None
        model.AddExactlyOne(opts)
        rel, proc = blocks_data[b]["release_time"], blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    return pick, ent, ex


def _gate_frozen_pair(model, cmp, blocks_data, bay, cand_bj, pick, ent, ex, b, j, frozen_j):
    for fb, Fb, ef, xf in frozen_j:
        cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
        for ci, (x1, y1, o1) in enumerate(cand_bj):
            flags = _geo_flags(bay, _blk(blocks_data, b, x1, y1, o1), Fb)
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci]], cond[key])


def _gate_window_pair(model, cmp, blocks_data, bay, cand_bj, cand_cj, pick, ent, ex, b, c, j):
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for ci, (x1, y1, o1) in enumerate(cand_bj):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for ck, (x2, y2, o2) in enumerate(cand_cj):
            flags = _geo_flags(bay, Xb, _blk(blocks_data, c, x2, y2, o2))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci], pick[c, j, ck]], cond[key])


def _add_window_gates(model, cmp, blocks_data, bays, window, frozen_by_bay, cand, pick, ent, ex):
    for j in range(len(bays)):
        for bi, b in enumerate(window):
            if not cand[b][j]:
                continue
            _gate_frozen_pair(model, cmp, blocks_data, bays[j], cand[b][j],
                              pick, ent, ex, b, j, frozen_by_bay[j])
            for c in window[bi + 1:]:
                if not cand[c][j]:
                    continue
                _gate_window_pair(model, cmp, blocks_data, bays[j], cand[b][j],
                                  cand[c][j], pick, ent, ex, b, c, j)


def _add_window_objective(model, blocks_data, window, cand, pick, ent, ex, nb, horizon, w1, w3):
    tard, pref_terms = [], []
    for b in window:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - int(blocks_data[b]["due_date"]), 0])
        tard.append(t)
        pref = blocks_data[b]["bay_preferences"]
        smax = max(pref)
        for j in range(nb):
            pen = smax - pref[j]
            if pen:
                for ci in range(len(cand[b][j])):
                    pref_terms.append(pen * pick[b, j, ci])
    model.Minimize(int(w1) * sum(tard) + int(w3) * sum(pref_terms))


def _extract_window_solution(solver, window, cand, pick, nb, ent, ex):
    out = {}
    for b in window:
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                if solver.Value(pick[b, j, ci]):
                    x, y, oi = cand[b][j][ci]
                    out[b] = {"block_id": b, "bay_id": j, "x": x, "y": y,
                             "orient_idx": oi, "entry": solver.Value(ent[b]),
                             "exit": solver.Value(ex[b])}
    return out


def _build_window_model(blocks_data, bays, window, frozen_by_bay, cand, horizon, w1, w3):
    nb = len(bays)
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    built = _add_window_vars(model, blocks_data, window, cand, nb, horizon)
    if built is None:
        return None
    pick, ent, ex = built
    _add_window_gates(model, cmp, blocks_data, bays, window, frozen_by_bay, cand, pick, ent, ex)
    _add_window_objective(model, blocks_data, window, cand, pick, ent, ex, nb, horizon, w1, w3)
    return model, pick, ent, ex


def _solve_window(blocks_data, bays, window, frozen_by_bay, cand, horizon,
                  cpsat_t, w1, w3):
    """CP-SAT solve for one window: each block jointly picks (bay, x, y,
    orient) + entry/exit, gated against other window blocks (same bay) and
    against frozen committed blocks (same bay) via the validated pairwise
    crane/collision encoding. Minimizes tardiness + preference penalty --
    Z1 dominates 81-97% of the objective on this instance class (see
    myalgorithm.py's _obvious_core_basin docstring), and Z2 (bay-load
    balance) cannot be computed exactly from a partial window since future
    windows' load is still unknown, so it is left out of the exact objective
    here rather than approximated with a number that could mislead the
    solver toward the wrong bay."""
    built = _build_window_model(blocks_data, bays, window, frozen_by_bay, cand, horizon, w1, w3)
    if built is None:
        return None
    model, pick, ent, ex = built

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return _extract_window_solution(solver, window, cand, pick, len(bays), ent, ex)


def construct(prob_info, deadline, window=25, commit_frac=0.6, cands_per_bay=6,
             per_window_t=None, greedy_floor_t=5.0):
    """Rolling-horizon CP-SAT construction. Processes blocks in release-time
    order; each iteration solves a window of the next `window` unplaced
    blocks jointly against a frozen context of still-active committed
    blocks, then commits the earliest-entering `commit_frac` share of the
    window and slides forward -- the rest stay pending and get
    re-considered together with the next batch of newly-eligible blocks, so
    a block near the window's edge can still be revised once it can see
    what comes after it, instead of being permanently locked in by an
    arbitrary window boundary.

    Falls back to a trivially-feasible greedy placement (see _greedy_place)
    for an entire pending batch if its CP-SAT solve can't produce any
    solution in budget, so the result is always complete and checkable even
    if some windows time out."""
    blocks_data = prob_info["blocks"]
    n = len(blocks_data)
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    w1 = prob_info["weights"]["w1"]
    w3 = prob_info["weights"]["w3"]

    order = sorted(range(n), key=lambda b: (blocks_data[b]["release_time"],
                                            blocks_data[b]["due_date"], b))
    committed: dict[int, dict] = {}
    pending: list[int] = []
    idx = 0

    while len(committed) < n:
        remain = deadline - time.monotonic()
        if remain < greedy_floor_t:
            break
        idx = _fill_pending(order, idx, pending, window, n)
        if not pending:
            break
        window_deadline = _window_deadline(remain, n, len(committed), len(pending),
                                           per_window_t, greedy_floor_t)
        pending = _run_window(prob_info, bays, blocks_data, committed, pending,
                              window_deadline, w1, w3, cands_per_bay, commit_frac)

    for b in pending:
        committed[b] = _greedy_place(prob_info, bays, committed, b)
    for b in order[idx:]:
        committed[b] = _greedy_place(prob_info, bays, committed, b)

    return {"operations": _build_operations(committed)}


def _build_operations(assignments: dict) -> dict:
    """EXIT-before-ENTRY per time-point (Stage 5 requires this ordering, see
    ogc2026_build_operations_ordering_bug), matching the encoding every other
    module in this project already produces."""
    buckets: dict[int, list] = {}
    for bid, a in assignments.items():
        buckets.setdefault(int(a["exit"]), []).append(
            {"type": "EXIT", "block_id": bid, "bay_id": a["bay_id"]})
        buckets.setdefault(int(a["entry"]), []).append(
            {"type": "ENTRY", "block_id": bid, "bay_id": a["bay_id"],
             "x": a["x"], "y": a["y"], "orient_idx": a["orient_idx"]})
    ops = {}
    for t in sorted(buckets):
        rows = buckets[t]
        exits = sorted((r for r in rows if r["type"] == "EXIT"), key=lambda r: r["block_id"])
        entries = sorted((r for r in rows if r["type"] == "ENTRY"), key=lambda r: r["block_id"])
        ops[str(t)] = exits + entries
    return ops
