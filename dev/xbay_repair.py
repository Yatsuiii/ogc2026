"""Cross-bay CP-SAT window repair -- Stage-1 kill-gate prototype.

Generalizes cpsat_repair.py with ONE new degree of freedom: a window block may RELOCATE to another
bay, not just re-place within its own. This is the move nothing in the pipeline makes explicitly for
tardiness -- the reinsertion engine re-places within a bay, Phase-4 rebalance moves cross-bay for
Z2/Z3 (its Z1 help is incidental decongestion), and the within-bay CP-SAT never leaves a bay.

Minimal kill-gate version: CP-SAT minimizes w1*Z1 + w3*Z3 over cross-bay candidates (both linear and
exact); the accept-gate keeps a move only if the WHOLE solution stays grader-feasible AND the full
objective (incl. Z2, via utils.check_feasibility -- the production gate) strictly drops. Z2 is left
to the gate here because the dense tardiness instances are Z1-dominated; Stage 2 adds Z2 to the
CP-SAT objective to reduce rejected solves.

Reuses the exact, feasibility-proven pairwise crane + Stage-5 tie-break encoding from cpsat_repair;
the only structural change is that candidates carry a bay id and a window pair interacts (gets crane/
collision gates) ONLY when both land in the same bay.

Run via dev/xbay_probe.py. Develops against archive/submissions/submission_v16; ported to a submission tree only if the
kill-gate passes.
"""
from __future__ import annotations

import os
import time

import baseline_greedy as bg
import myalgorithm as M
from cpsat_repair import _blk, _Cmp, _gate, _geo_flags, _HAVE_ORTOOLS, _KEYS, _pair_conds
from utils import check_feasibility

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _candidates_xbay(blocks_data, bid, cand_bays, bays, frozen_by_bay, real, cap):
    """Candidates (bay_j, x, y, oi) for bid across cand_bays; always includes the current placement
    so a feasible selection exists. Positions per bay come from the baseline generator screened by
    that bay's frozen blocks."""
    out = [(real["bay_id"], real["x"], real["y"], real["orient_idx"])]
    seen = {tuple(out[0])}
    per_bay = max(2, cap // max(1, len(cand_bays)))
    for bj in cand_bays:
        bay = bays[bj]
        frozen_blocks = [f[1] for f in frozen_by_bay.get(bj, [])]
        got = 0
        for oi in range(len(blocks_data[bid]["shape"])):
            bb = bg._block_bbox(blocks_data[bid], oi)
            if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
                continue
            for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
                key = (bj, int(px), int(py), oi)
                if key not in seen and bay.contains_block(_blk(blocks_data, bid, px, py, oi)):
                    seen.add(key)
                    out.append(key)
                    got += 1
                if got >= per_bay:
                    break
            if got >= per_bay:
                break
    return out


def _add_pair_xbay(model, cmp, blocks_data, bays, cand, pick, ent, ex, b, c):
    """Window pair (b, c): emit the crane/collision/Stage-5 gate only for SAME-bay candidate pairs;
    candidates in different bays never interact spatially."""
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for ci, (bj1, x1, y1, o1) in enumerate(cand[b]):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for ck, (bj2, x2, y2, o2) in enumerate(cand[c]):
            if bj1 != bj2:
                continue
            flags = _geo_flags(bays[bj1], Xb, _blk(blocks_data, c, x2, y2, o2))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, ci], pick[c, ck]], cond[key])


def _add_frozen_xbay(model, cmp, blocks_data, bays, cand, pick, ent, ex, b, frozen_by_bay):
    """Window block b vs the frozen blocks in WHATEVER bay each of its candidates lands in."""
    for ci, (bj, x1, y1, o1) in enumerate(cand[b]):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for fb, Fb, ef, xf in frozen_by_bay.get(bj, []):
            cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
            flags = _geo_flags(bays[bj], Xb, Fb)
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, ci]], cond[key])


def _setup_vars(model, cand, window, blocks_data, horizon):
    pick, ent, ex = {}, {}, {}
    for b in window:
        for ci in range(len(cand[b])):
            pick[b, ci] = model.NewBoolVar(f"p_{b}_{ci}")
        model.AddExactlyOne(pick[b, ci] for ci in range(len(cand[b])))
        rel, proc = blocks_data[b]["release_time"], blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    return pick, ent, ex


def _objective(model, cand, pick, ex, window, blocks_data, horizon, w1, w3):
    tard = []
    for b in window:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - blocks_data[b]["due_date"], 0])
        tard.append(t)
    z3 = []
    for b in window:
        mp = max(blocks_data[b]["bay_preferences"])
        for ci, (bj, x, y, o) in enumerate(cand[b]):
            pen = mp - blocks_data[b]["bay_preferences"][bj]
            if pen:
                z3.append(pick[b, ci] * pen)
    return w1 * sum(tard) + (w3 * sum(z3) if z3 else 0)


def _extract(solver, cand, pick, ent, ex, window):
    out = {}
    for b in window:
        for ci in range(len(cand[b])):
            if solver.Value(pick[b, ci]):
                bj, x, y, oi = cand[b][ci]
                out[b] = (bj, x, y, oi, solver.Value(ent[b]), solver.Value(ex[b]))
    return out


def _count_moved(out, cand):
    """How many window blocks the solver placed in a DIFFERENT bay than their current (cand[b][0])."""
    return sum(1 for b, (bj, *_rest) in out.items() if bj != cand[b][0][0])


def _solve_window_xbay(prob_info, blocks_data, bays, window, frozen_by_bay, cand, horizon, cpsat_t):
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    pick, ent, ex = _setup_vars(model, cand, window, blocks_data, horizon)
    for i in range(len(window)):
        _add_frozen_xbay(model, cmp, blocks_data, bays, cand, pick, ent, ex, window[i], frozen_by_bay)
        for k in range(i + 1, len(window)):
            _add_pair_xbay(model, cmp, blocks_data, bays, cand, pick, ent, ex, window[i], window[k])
    w1, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w3"]
    model.Minimize(_objective(model, cand, pick, ex, window, blocks_data, horizon, w1, w3))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    out = _extract(solver, cand, pick, ent, ex, window)
    if os.environ.get("XBAY_DEBUG"):
        print(f"    [solve] status={solver.StatusName(status)} obj={solver.ObjectiveValue():.0f} "
              f"bound={solver.BestObjectiveBound():.0f} relocated={_count_moved(out, cand)}/{len(window)}",
              flush=True)
    return out


def _bay_loads(assignments, blocks_data, n_bays):
    load = [0.0] * n_bays
    for a in assignments.values():
        load[a["bay_id"]] += blocks_data[a["block_id"]]["workload"]
    return load


def _pick_src_dst(assignments, blocks_data, bays):
    """Return (most-tardy bay src, other bays least-loaded-first) or (None, None) if no tardiness."""
    bayt = {}
    for bid, a in assignments.items():
        t = max(0.0, a["exit"] - blocks_data[bid]["due_date"])
        if t > 0:
            bayt[a["bay_id"]] = bayt.get(a["bay_id"], 0.0) + t
    if not bayt:
        return None, None
    src = max(bayt, key=bayt.get)
    load = _bay_loads(assignments, blocks_data, len(bays))
    others = sorted((j for j in range(len(bays)) if j != src), key=lambda j: load[j])
    return src, others


def _build_frozen_cand(assignments, blocks_data, bays, window, cand_bays, cands):
    """Frozen-block lists per bay (everything not in the window) and cross-bay candidates per window block."""
    wset = set(window)
    frozen_by_bay = {j: [] for j in range(len(bays))}
    for bid, a in assignments.items():
        if bid in wset:
            continue
        frozen_by_bay[a["bay_id"]].append(
            (bid, _blk(blocks_data, bid, a["x"], a["y"], a["orient_idx"]), a["entry"], a["exit"]))
    cand = {b: _candidates_xbay(blocks_data, b, cand_bays, bays, frozen_by_bay, assignments[b], cands)
            for b in window}
    return frozen_by_bay, cand


def _select_window_xbay(prob_info, assignments, blocks_data, bays, win, cands, alt_bays, dst_take=0):
    """Window = most-tardy bay's top-`win` tardy blocks, candidates across that bay + the `alt_bays`
    least-loaded others. With dst_take>0 the window ALSO pulls the `dst_take` earliest-exiting blocks
    of the least-loaded bay, so CP-SAT can REARRANGE the destination (not just drop into frozen slots)
    -- the joint cross-bay move. Returns the CP-SAT inputs or None."""
    src, others = _pick_src_dst(assignments, blocks_data, bays)
    if src is None:
        return None
    cand_bays = [src] + others[:alt_bays]
    src_ids = sorted((bid for bid, a in assignments.items() if a["bay_id"] == src),
                     key=lambda b: max(0.0, assignments[b]["exit"] - blocks_data[b]["due_date"]),
                     reverse=True)[:win]
    if not any(assignments[b]["exit"] - blocks_data[b]["due_date"] > 0 for b in src_ids):
        return None
    window = list(src_ids)
    if dst_take > 0 and others:
        dst = others[0]
        window += sorted((bid for bid, a in assignments.items() if a["bay_id"] == dst),
                         key=lambda b: assignments[b]["exit"])[:dst_take]
    frozen_by_bay, cand = _build_frozen_cand(assignments, blocks_data, bays, window, cand_bays, cands)
    horizon = max(a["exit"] for a in assignments.values())
    return src, cand_bays, window, frozen_by_bay, cand, horizon


def _full_obj(prob_info, assignments):
    r = check_feasibility(prob_info, {"operations": M._build_operations(assignments)})
    return r["objective"] if r["feasible"] else None


def _attempt_xbay(prob_info, assignments, blocks_data, bays, sel, deadline, cpsat_t, before_obj):
    """Solve one cross-bay window; keep it iff the WHOLE solution stays feasible and the full
    objective strictly drops. Returns the new objective if accepted, else None (reverted)."""
    _src, _cb, window, frozen_by_bay, cand, horizon = sel
    if deadline - time.monotonic() < 1.0:
        return None
    budget = min(cpsat_t, deadline - time.monotonic())
    sol = _solve_window_xbay(prob_info, blocks_data, bays, window, frozen_by_bay, cand, horizon, budget)
    if sol is None:
        return None
    saved = {b: dict(assignments[b]) for b in window}
    for b, (bj, x, y, oi, e, xx) in sol.items():
        assignments[b].update({"bay_id": bj, "x": x, "y": y, "orient_idx": oi, "entry": e, "exit": xx})
    after = _full_obj(prob_info, assignments)
    if after is not None and after < before_obj - 1e-6:
        return after
    for b in window:
        assignments[b] = saved[b]
    return None


def repair_xbay(prob_info, assignments, deadline, win=8, cands=8, cpsat_t=20.0, alt_bays=1,
                dst_take=0, max_repairs=20):
    """Run cross-bay CP-SAT window repairs while time remains. Mutates `assignments` in place,
    keeping each repair only if the full solution stays feasible and the full objective strictly
    drops. dst_take>0 makes the window joint (source tardy blocks + destination blocks, all
    re-optimizable). Returns (accepted_count, final_objective). No-op (0, None) if ortools is missing."""
    if not _HAVE_ORTOOLS:
        return 0, None
    blocks_data = prob_info["blocks"]
    bays = [bg.Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    cur = _full_obj(prob_info, assignments)
    accepted = 0
    for _ in range(max_repairs):
        if time.monotonic() >= deadline:
            break
        sel = _select_window_xbay(prob_info, assignments, blocks_data, bays, win, cands, alt_bays,
                                  dst_take)
        if sel is None:
            break
        got = _attempt_xbay(prob_info, assignments, blocks_data, bays, sel, deadline, cpsat_t, cur)
        if got is None:
            break
        cur = got
        accepted += 1
    return accepted, cur
