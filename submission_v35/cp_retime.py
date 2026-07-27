"""CP re-timing: per-bay GLOBAL entry-time re-optimization over the engine's FIXED layout.

The reinsertion engine moves one block at a time and cannot solve the global entry-ORDERING
of a bay's blocks over their fixed spatial conflict graph -- a hard disjunctive-scheduling
problem. This module fixes every block's (x, y, orient) exactly as the engine left them
(so geometry/crane feasibility is unchanged) and lets CP-SAT re-choose all ENTRY times at
once to minimize tardiness, warm-started from the engine's own schedule (=> can only improve).

Local validation (research/cp_timing.py, ortools): -19% to -60% Z1 on the dense set
(prob_40 -60%, prob_27 -24%, prob_38 -19%), all real-check feasible; monotone hold on
already-optimal bays (prob_31 -0.2%). Pure Z1 reducer: never changes bay/placement, so
Z2/Z3 are untouched. ortools is in the grader env (ogc2026_env.yml). Any failure -> no-op;
the caller's full check_feasibility + strictly-better gate is the ultimate guard.

Model per bay: entry_i in [release, horizon], exit_i = entry_i + proc_i, minimize sum
tardiness, subject to (1) spatial-collision pairs => time-disjoint, (2) directional crane
ordering (if B obstructs A's entry/exit sweep at the fixed positions, A must not enter/exit
while B is present; entry obstructions use a STRICT start to avoid the Stage-5 same-time-entry
tie that replay orders by block-id). Horizon covers the engine's max exit + slack.
"""
from __future__ import annotations

import time

import baseline_greedy as bg
from utils import Bay, Block, check_feasibility

try:
    from ortools.sat.python import cp_model
    _HAVE_ORTOOLS = True
except ImportError:  # pragma: no cover - server has ortools per ogc2026_env.yml
    _HAVE_ORTOOLS = False


def _blk(blocks_data, bid, a):
    return Block(block_id=bid, block_data=blocks_data[bid],
                 x=int(round(a["x"])), y=int(round(a["y"])), orient_idx=a["orient_idx"])


def _crane_flags(bay, bi, bk):
    """(collide, k_blocks_i_entry, i_blocks_k_entry, k_blocks_i_exit, i_blocks_k_exit)
    at the fixed placements. Uses bg.check_* which myalgorithm has patched to the fast
    compiled geometry by the time this runs."""
    return (bool(bg.check_collisions(bay, [bi, bk])),
            bool(bg.check_entry(bay, [bk], bi, fast=True)),
            bool(bg.check_entry(bay, [bi], bk, fast=True)),
            bool(bg.check_exit(bay, [bi, bk], bi, fast=True)),
            bool(bg.check_exit(bay, [bi, bk], bk, fast=True)))


def _build_pair_constraints(m, e, bids, blk, bay, procs):
    """Collision time-disjunction + directional crane ordering for every pair."""
    def notpresent(lhs, ek, pk, strict):
        bo = m.NewBoolVar("")
        m.Add(lhs <= ek - (1 if strict else 0)).OnlyEnforceIf(bo)
        m.Add(lhs >= ek + pk).OnlyEnforceIf(bo.Not())
    for a in range(len(bids)):
        for c in range(a + 1, len(bids)):
            i, k = bids[a], bids[c]
            pi, pk = procs[i], procs[k]
            col, kei, ike, kxi, ixk = _crane_flags(bay, blk[i], blk[k])
            if col:
                b1 = m.NewBoolVar("")
                m.Add(e[i] + pi <= e[k]).OnlyEnforceIf(b1)
                m.Add(e[k] + pk <= e[i]).OnlyEnforceIf(b1.Not())
            if kei:
                notpresent(e[i], e[k], pk, True)
            if ike:
                notpresent(e[k], e[i], pi, True)
            if kxi:
                notpresent(e[i] + pi, e[k], pk, False)
            if ixk:
                notpresent(e[k] + pk, e[i], pi, False)


def _solve_bay(prob_info, bay_id, bids, assignments, horizon, tl):
    """Return {bid: new_entry} minimizing bay tardiness (warm-started), or None."""
    bd = prob_info["blocks"]
    bay = Bay.from_dict(prob_info["bays"][bay_id], bay_id)
    procs = {i: bd[i]["processing_time"] for i in bids}
    blk = {i: _blk(bd, i, assignments[i]) for i in bids}
    m = cp_model.CpModel()
    e, tard = {}, {}
    for i in bids:
        b = bd[i]
        e[i] = m.NewIntVar(b["release_time"], horizon - b["processing_time"], f"e{i}")
        m.AddHint(e[i], int(assignments[i]["entry_time"]))
        tard[i] = m.NewIntVar(0, horizon, f"t{i}")
        m.Add(tard[i] >= e[i] + b["processing_time"] - b["due_date"])
    _build_pair_constraints(m, e, bids, blk, bay, procs)
    m.Minimize(sum(tard.values()))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = max(1.0, tl)
    s.parameters.num_search_workers = 8
    st = s.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return {i: int(s.Value(e[i])) for i in bids}


def _bay_tard(prob_info, bids, entry_of):
    bd = prob_info["blocks"]
    return sum(max(0, entry_of[i] + bd[i]["processing_time"] - bd[i]["due_date"]) for i in bids)


def retime(prob_info, assignments, deadline, per_bay_t=25.0):
    """Re-time each bay's blocks. Mutates assignments (entry_time/exit_time) in place,
    keeping a bay's new schedule only if its tardiness strictly drops. Returns the number
    of bays improved (0 on any failure / no gain). Bay/placement never change."""
    if not _HAVE_ORTOOLS:
        return 0
    by_bay = {}
    for bid, a in assignments.items():
        by_bay.setdefault(a["bay_id"], []).append(bid)
    horizon = (max(int(a["exit_time"]) for a in assignments.values())
               + max(b["processing_time"] for b in prob_info["blocks"]) + 5)
    improved = 0
    # tardiest bays first so the reserved budget hits the biggest wins
    order = sorted(by_bay, key=lambda j: -_bay_tard(
        prob_info, by_bay[j], {i: assignments[i]["entry_time"] for i in by_bay[j]}))
    for j in order:
        if deadline - time.monotonic() < 3.0:
            break
        bids = by_bay[j]
        cur = _bay_tard(prob_info, bids, {i: assignments[i]["entry_time"] for i in bids})
        if cur <= 0:
            continue
        budget = min(per_bay_t, deadline - time.monotonic() - 1.0)
        try:
            new_e = _solve_bay(prob_info, j, bids, assignments, horizon, budget)
        except Exception:  # noqa: BLE001 -- any solver error -> keep this bay unchanged
            new_e = None
        if not new_e:
            continue
        if _bay_tard(prob_info, bids, new_e) < cur - 1e-9:
            for i in bids:
                p = prob_info["blocks"][i]["processing_time"]
                assignments[i]["entry_time"] = new_e[i]
                assignments[i]["exit_time"] = new_e[i] + p
            improved += 1
    return improved


__all__ = ["retime", "check_feasibility"]
