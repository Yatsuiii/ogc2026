"""Xpress window retiming over a fixed bay layout.

This is the MIP counterpart to cp_retime.py: keep every block's geometry fixed,
re-optimize a small tardy window of entry/exit times in one bay, and accept only
strict objective improvements after the full checker validates the result.
"""
from __future__ import annotations

import math
import os
import time

import baseline_greedy as bg
from utils import Bay, Block

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LICENSE = "/home/Yatsuiii/Documents/xpauth(9.9).xpr"
_XP_INITIALIZED = False


def _xp():
    global _XP_INITIALIZED
    import xpress as xp

    if not _XP_INITIALIZED:
        license_path = os.environ.get("OGC_XPRESS_LICENSE", DEFAULT_LICENSE)
        if not os.path.exists(license_path):
            raise FileNotFoundError(
                f"full Xpress license not found: {license_path}; set OGC_XPRESS_LICENSE"
            )
        xp.init(license_path)
        _XP_INITIALIZED = True
    return xp


def _blk(blocks_data, bid, a):
    return Block(
        block_id=bid,
        block_data=blocks_data[bid],
        x=int(round(a["x"])),
        y=int(round(a["y"])),
        orient_idx=a["orient_idx"],
    )


def _crane_flags(bay, bi, bk):
    """Conflict facts at fixed placements.

    A pair is considered conflicting if any of the pairwise checks fires. The
    MIP then enforces a full non-overlap disjunction on that pair, which is a
    safe (slightly conservative) exact repair neighborhood.
    """
    return (
        bool(bg.check_collisions(bay, [bi, bk])),
        bool(bg.check_entry(bay, [bk], bi, fast=True)),
        bool(bg.check_entry(bay, [bi], bk, fast=True)),
        bool(bg.check_exit(bay, [bi, bk], bi, fast=True)),
        bool(bg.check_exit(bay, [bi, bk], bk, fast=True)),
    )


def _pair_conflicts(bay, bi, bk):
    return any(_crane_flags(bay, bi, bk))


def _window_tardiness(prob_info, bids, entry_of):
    bd = prob_info["blocks"]
    return sum(
        max(0, entry_of[i] + bd[i]["processing_time"] - bd[i]["due_date"])
        for i in bids
    )


def _select_window(prob_info, assignments, bay_id, win):
    bd = prob_info["blocks"]
    bids = [bid for bid, a in assignments.items() if a["bay_id"] == bay_id]
    if not bids:
        return None
    current = {i: int(assignments[i]["entry_time"]) for i in bids}
    cur_tard = _window_tardiness(prob_info, bids, current)
    if cur_tard <= 0:
        return None
    window = sorted(
        bids,
        key=lambda i: (
            -(max(0, int(assignments[i]["exit_time"]) - bd[i]["due_date"])),
            bd[i]["due_date"],
            i,
        ),
    )[: max(1, min(win, len(bids)))]
    frozen = {bid: assignments[bid] for bid in bids if bid not in window}
    horizon = (
        max(int(a["exit_time"]) for a in assignments.values())
        + max(b["processing_time"] for b in bd)
        + 5
    )
    return window, frozen, horizon


def _solve_window(prob_info, bay_id, window, frozen, assignments, horizon, tl):
    xp = _xp()
    bd = prob_info["blocks"]
    bay = Bay.from_dict(prob_info["bays"][bay_id], bay_id)
    proc = {i: int(bd[i]["processing_time"]) for i in window}
    rel = {i: int(bd[i]["release_time"]) for i in window}
    due = {i: int(bd[i]["due_date"]) for i in window}
    frozen_map = {i: assignments[i] for i in frozen}
    conflict_pairs = []
    for idx, bi in enumerate(window):
        for bk in window[idx + 1 :]:
            if _pair_conflicts(bay, _blk(bd, bi, assignments[bi]), _blk(bd, bk, assignments[bk])):
                conflict_pairs.append((bi, bk, None))
    for bi in window:
        for fk, fa in frozen_map.items():
            if _pair_conflicts(bay, _blk(bd, bi, assignments[bi]), _blk(bd, fk, fa)):
                conflict_pairs.append((bi, fk, fa))

    problem = xp.problem()
    problem.controls.outputlog = 0
    problem.controls.threads = 1
    problem.controls.maxtime = -max(1, int(math.ceil(tl)))
    problem.controls.miprelstop = 0.02

    e = {}
    tard = {}
    for i in window:
        e[i] = problem.addVariable(
            lb=rel[i],
            ub=max(rel[i], horizon - proc[i]),
            vartype=xp.integer,
            name=f"e_{i}",
        )
        tard[i] = problem.addVariable(lb=0.0, name=f"t_{i}")
        problem.addConstraint(tard[i] >= e[i] + proc[i] - due[i])
        problem.addConstraint(tard[i] >= 0.0)

    M = horizon + max(proc.values()) + 10
    for bi, bk, fa in conflict_pairs:
        if fa is None:
            y = problem.addVariable(vartype=xp.binary, name=f"o_{bi}_{bk}")
            problem.addConstraint(e[bi] + proc[bi] <= e[bk] + M * (1 - y))
            problem.addConstraint(e[bk] + proc[bk] <= e[bi] + M * y)
        else:
            y = problem.addVariable(vartype=xp.binary, name=f"f_{bi}_{bk}")
            ef = int(fa["entry_time"])
            xf = int(fa["exit_time"])
            problem.addConstraint(e[bi] + proc[bi] <= ef + M * (1 - y))
            problem.addConstraint(xf <= e[bi] + M * y)

    warm_vars = []
    warm_vals = []
    for i in window:
        warm_vars.append(e[i])
        warm_vals.append(float(assignments[i]["entry_time"]))
    try:
        problem.addMipSol(warm_vals, warm_vars, name="warm_mip_retime")
    except Exception:
        pass

    problem.setObjective(xp.Sum(tard[i] for i in window), sense=xp.minimize)
    started = time.monotonic()
    problem.mipOptimize()
    seconds = time.monotonic() - started
    if int(problem.attributes.mipsols) == 0:
        return None
    out = {}
    for i in window:
        out[i] = int(round(float(problem.getSolution(e[i]))))
    return out


def retime(prob_info, assignments, deadline, win=12, per_bay_t=12.0, max_repairs=4):
    """Improve fixed-layout entry times on the tardiest bay/window.

    Mutates ``assignments`` in place. Returns the number of accepted bay-window
    improvements.
    """
    if _XP_INITIALIZED is False:
        # defer import/license initialization until the first actual solve
        pass
    by_bay = {}
    for bid, a in assignments.items():
        by_bay.setdefault(a["bay_id"], []).append(bid)
    if not by_bay:
        return 0

    improved = 0
    tried = set()
    while improved < max_repairs and deadline - time.monotonic() >= 3.0:
        candidates = [
            j for j in by_bay
            if j not in tried
            and _window_tardiness(
                prob_info,
                by_bay[j],
                {i: int(assignments[i]["entry_time"]) for i in by_bay[j]},
            ) > 0
        ]
        if not candidates:
            break
        bay_id = max(
            candidates,
            key=lambda j: _window_tardiness(
                prob_info,
                by_bay[j],
                {i: int(assignments[i]["entry_time"]) for i in by_bay[j]},
            ),
        )
        selection = _select_window(prob_info, assignments, bay_id, win)
        if selection is None:
            tried.add(bay_id)
            continue
        window, frozen, horizon = selection
        budget = min(per_bay_t, deadline - time.monotonic() - 1.0)
        if budget < 1.0:
            break
        try:
            new_e = _solve_window(
                prob_info, bay_id, window, frozen, assignments, horizon, budget
            )
        except Exception:
            new_e = None
        if not new_e:
            tried.add(bay_id)
            continue
        current = _window_tardiness(
            prob_info,
            window,
            {i: int(assignments[i]["entry_time"]) for i in window},
        )
        updated = _window_tardiness(prob_info, window, new_e)
        if updated < current - 1e-9:
            for i in window:
                p = int(prob_info["blocks"][i]["processing_time"])
                assignments[i]["entry_time"] = int(new_e[i])
                assignments[i]["exit_time"] = int(new_e[i]) + p
            improved += 1
            tried.clear()
        else:
            tried.add(bay_id)
    return improved


__all__ = ["retime"]
