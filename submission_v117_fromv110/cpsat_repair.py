"""CP-SAT window repair: an LNS sub-solver that re-optimizes a contended window of a
bay's blocks (positions, orientations, and entry/exit times) jointly, minimizing real
tardiness, where the greedy reinsertion engine is stuck in its placement basin.

Why this exists: every local-search move in myalgorithm rests on the greedy
`_try_place_block` primitive and reconverges to the same basin (validated across nine
move sets). CP-SAT searches the window GLOBALLY, so it escapes that basin. The grader's
feasibility is purely pairwise (utils.check_* test each existing block independently),
so crane/collision conflicts encode as reified constraints; Stage 5's chronological
replay (the authoritative check) adds block-id tie-breaks at coincident times, modeled
exactly below.

Contract: repair() mutates `assignments` in place, keeping a window change only if the
bay stays grader-feasible AND its tardiness strictly drops. Window changes never move a
block to another bay, so Z2/Z3 are untouched -- this is a pure Z1 reducer. ortools is in
the grading environment (ogc2026_env.yml: ortools==9.15.6755); if the import ever fails,
repair() is a no-op. The caller's final full check_feasibility is the ultimate gate.
"""
from __future__ import annotations

import time

import baseline_greedy as bg
from utils import Bay, Block, check_collisions, check_entry, check_exit, check_feasibility

try:
    from ortools.sat.python import cp_model
    _HAVE_ORTOOLS = True
except ImportError:  # pragma: no cover - server has ortools per ogc2026_env.yml
    _HAVE_ORTOOLS = False


def _blk(blocks_data, bid, x, y, oi):
    return Block(block_id=bid, block_data=blocks_data[bid],
                 x=int(round(x)), y=int(round(y)), orient_idx=oi)


def _candidates(blocks_data, bid, bay, frozen_blocks, real, cap):
    """Individually bay-valid (x, y, orient) placements for bid; always includes the
    current placement so a feasible selection exists, padded from the baseline generator."""
    out = [(real["x"], real["y"], real["orient_idx"])]
    seen = {tuple(out[0])}
    for oi in range(len(blocks_data[bid]["shape"])):
        bb = bg._block_bbox(blocks_data[bid], oi)
        if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key not in seen and bay.contains_block(_blk(blocks_data, bid, px, py, oi)):
                seen.add(key)
                out.append(key)
            if len(out) >= cap:
                return out
    return out


def _geo_flags(bay, Xb, Xc):
    """5 time-independent geometric facts for a candidate-position pair, matching the
    grader's pairwise checks: (collide, c obstructs b entry, b obstructs c entry,
    c obstructs b exit, b obstructs c exit)."""
    return (bool(check_collisions(bay, [Xb, Xc])),
            bool(check_entry(bay, [Xc], Xb, fast=True)),
            bool(check_entry(bay, [Xb], Xc, fast=True)),
            bool(check_exit(bay, [Xc], Xb, fast=True)),
            bool(check_exit(bay, [Xb], Xc, fast=True)))


class _Cmp:
    """Reified integer comparisons over CP-SAT vars/constants."""
    def __init__(self, model):
        self.m = model

    def ge(self, a, b):
        v = self.m.NewBoolVar("")
        self.m.Add(a >= b).OnlyEnforceIf(v)
        self.m.Add(a < b).OnlyEnforceIf(v.Not())
        return v

    def lt(self, a, b):
        return self.ge(a, b).Not()

    def le(self, a, b):
        return self.ge(b, a)


def _present_at_entry(cmp, eP, xP, eQ, idP, idQ):
    """Stage-5 test: is P present when Q ENTERs at eQ? (eP<eQ, or eP==eQ with idP<idQ
    since lower id is processed first) AND xP>eQ."""
    earlier = cmp.le(eP, eQ) if idP < idQ else cmp.lt(eP, eQ)
    return [earlier, cmp.lt(eQ, xP)]


def _present_at_exit(cmp, eP, xP, xQ, idP, idQ):
    """Stage-5 test: is P present when Q EXITs at xQ? eP<xQ AND (xP>xQ, or xP==xQ with
    idP>idQ since same-time EXITs process in id order and P leaves after Q)."""
    still = cmp.ge(xP, xQ) if idP > idQ else cmp.lt(xQ, xP)
    return [cmp.lt(eP, xQ), still]


def _pair_conds(cmp, eb, xb, b, ec, xc, c):
    """Active conditions per geom flag for a block pair, matching Stage 5 exactly. Keys
    align with _geo_flags(bay, Xb, Xc) order."""
    return {
        "coll": [cmp.lt(eb, xc), cmp.lt(ec, xb)],
        "c_be": _present_at_entry(cmp, ec, xc, eb, c, b),
        "b_ce": _present_at_entry(cmp, eb, xb, ec, b, c),
        "c_bx": _present_at_exit(cmp, ec, xc, xb, c, b),
        "b_cx": _present_at_exit(cmp, eb, xb, xc, b, c),
    }


_KEYS = ("coll", "c_be", "b_ce", "c_bx", "b_cx")


def _gate(model, lits, active):
    """Forbid (all lits true AND all active conditions hold)."""
    model.AddBoolOr([x.Not() for x in lits] + [a.Not() for a in active])


def _add_window_pair(model, cmp, blocks_data, bay, cand, pick, ent, ex, b, c):
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for ci, (x1, y1, o1) in enumerate(cand[b]):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for ck, (x2, y2, o2) in enumerate(cand[c]):
            flags = _geo_flags(bay, Xb, _blk(blocks_data, c, x2, y2, o2))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, ci], pick[c, ck]], cond[key])


def _add_frozen(model, cmp, blocks_data, bay, cand, pick, ent, ex, b, frozen):
    for fb, Fb, ef, xf in frozen:
        cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
        for ci, (x1, y1, o1) in enumerate(cand[b]):
            flags = _geo_flags(bay, _blk(blocks_data, b, x1, y1, o1), Fb)
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, ci]], cond[key])


def _solve_window(blocks_data, bay, window, frozen, cand, horizon, cpsat_t):
    """Build and solve the window CP-SAT model. Returns {bid: (x, y, oi, entry, exit)}
    for the best feasible solution, or None."""
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    pick, ent, ex = {}, {}, {}
    for b in window:
        for ci in range(len(cand[b])):
            pick[b, ci] = model.NewBoolVar(f"p_{b}_{ci}")
        model.AddExactlyOne(pick[b, ci] for ci in range(len(cand[b])))
        rel, proc = blocks_data[b]["release_time"], blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    for i in range(len(window)):
        _add_frozen(model, cmp, blocks_data, bay, cand, pick, ent, ex, window[i], frozen)
        for k in range(i + 1, len(window)):
            _add_window_pair(model, cmp, blocks_data, bay, cand, pick, ent, ex, window[i], window[k])
    tard = []
    for b in window:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - blocks_data[b]["due_date"], 0])
        tard.append(t)
    model.Minimize(sum(tard))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    st = solver.Solve(model)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    out = {}
    for b in window:
        for ci in range(len(cand[b])):
            if solver.Value(pick[b, ci]):
                x, y, oi = cand[b][ci]
                out[b] = (x, y, oi, solver.Value(ent[b]), solver.Value(ex[b]))
    return out


def _bay_tardiness(assignments, bay_id, blocks_data):
    return sum(max(0.0, a["exit"] - blocks_data[a["block_id"]]["due_date"])
               for a in assignments.values() if a["bay_id"] == bay_id)


def _bay_feasible(prob_info, assignments, bay_id, blocks_data):
    """Grader feasibility of one bay in isolation (bays are independent), via an
    order-preserving single-bay mini-instance so Stage-5 id tie-breaks match the full
    instance."""
    ids = sorted(bid for bid, a in assignments.items() if a["bay_id"] == bay_id)
    remap = {bid: i for i, bid in enumerate(ids)}
    mini = {"name": "m", "bays": [prob_info["bays"][bay_id]],
            "blocks": [blocks_data[b] for b in ids], "weights": prob_info["weights"]}
    buckets = {}
    for bid in ids:
        a = assignments[bid]
        buckets.setdefault(int(a["exit"]), []).append((0, remap[bid], "EXIT", a))
        buckets.setdefault(int(a["entry"]), []).append((1, remap[bid], "ENTRY", a))
    ops = {}
    for t in sorted(buckets):
        row = []
        for _, mid, kind, a in sorted(buckets[t], key=lambda r: (r[0], r[1])):
            if kind == "ENTRY":
                row.append({"type": "ENTRY", "block_id": mid, "bay_id": 0,
                            "x": a["x"], "y": a["y"], "orient_idx": a["orient_idx"]})
            else:
                row.append({"type": "EXIT", "block_id": mid, "bay_id": 0})
        ops[str(t)] = row
    return check_feasibility(mini, {"operations": ops})["feasible"]


def _select_window(prob_info, assignments, blocks_data, win, cands):
    """Pick the tardiest bay's most-tardy window and build its CP-SAT inputs. Returns
    (bay_id, bay, window, frozen, cand, horizon) or None when no tardy window remains."""
    bayt = {}
    for bid, a in assignments.items():
        t = max(0.0, a["exit"] - blocks_data[bid]["due_date"])
        if t > 0:
            bayt[a["bay_id"]] = bayt.get(a["bay_id"], 0.0) + t
    if not bayt:
        return None
    j = max(bayt, key=bayt.get)
    bay = Bay.from_dict(prob_info["bays"][j], j)
    bay_ids = sorted([bid for bid, a in assignments.items() if a["bay_id"] == j],
                     key=lambda b: max(0.0, assignments[b]["exit"] - blocks_data[b]["due_date"]),
                     reverse=True)
    window = bay_ids[:win]
    if not any(assignments[b]["exit"] - blocks_data[b]["due_date"] > 0 for b in window):
        return None
    frozen = [(fb, _blk(blocks_data, fb, assignments[fb]["x"], assignments[fb]["y"],
                        assignments[fb]["orient_idx"]),
               assignments[fb]["entry"], assignments[fb]["exit"]) for fb in bay_ids[win:]]
    cand = {b: _candidates(blocks_data, b, bay, [f[1] for f in frozen],
                           assignments[b], cands) for b in window}
    horizon = max(assignments[b]["exit"] for b in bay_ids)
    return j, bay, window, frozen, cand, horizon


def _attempt(prob_info, assignments, blocks_data, sel, deadline, cpsat_t):
    """Solve one window and keep it iff the bay stays feasible and its tardiness drops.
    Returns True if accepted; False if no solution, no gain, or infeasible (revert)."""
    j, bay, window, frozen, cand, horizon = sel
    before = _bay_tardiness(assignments, j, blocks_data)
    remain = deadline - time.monotonic()
    if remain < 1.0:
        return False
    budget = min(cpsat_t, remain)
    sol = _solve_window(blocks_data, bay, window, frozen, cand, horizon, budget)
    if sol is None:
        return False
    saved = {b: dict(assignments[b]) for b in window}
    for b, (x, y, oi, e, xx) in sol.items():
        assignments[b].update({"x": x, "y": y, "orient_idx": oi, "entry": e, "exit": xx})
    if (_bay_tardiness(assignments, j, blocks_data) < before - 1e-6
            and _bay_feasible(prob_info, assignments, j, blocks_data)):
        return True
    for b in window:
        assignments[b] = saved[b]
    return False


def repair(prob_info, assignments, deadline, win=15, cands=6, cpsat_t=20.0,
           max_repairs=20):
    """Run CP-SAT window repairs while time remains. Mutates `assignments` in place,
    keeping each repair only if the bay stays feasible and its tardiness strictly drops.
    Returns the number of accepted repairs."""
    if not _HAVE_ORTOOLS:
        return 0
    blocks_data = prob_info["blocks"]
    accepted = 0
    for _ in range(max_repairs):
        if time.monotonic() >= deadline:
            break
        sel = _select_window(prob_info, assignments, blocks_data, win, cands)
        if sel is None or not _attempt(prob_info, assignments, blocks_data, sel, deadline, cpsat_t):
            break
        accepted += 1
    return accepted
