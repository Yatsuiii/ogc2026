"""Large-window multi-bay CP-SAT repair on an already-converged incumbent.

The existing cross-bay kill-gate tested 24-block joint windows (position +
timing + bay assignment, solved exactly) against the engine's converged
solution and found zero improvement -- local repair at that scale has no
headroom. This tests whether 24 was simply too small a window: repeatedly
re-optimizes the CURRENT TARDIEST blocks across ALL bays jointly (not
restricted to one bay, unlike cpsat_repair.py) at a larger window size,
keeping everything outside the window frozen. Reuses the validated multi-bay
CP-SAT model builder from research/claude_rolling_horizon/rolling_construct.py
(same pairwise crane/collision encoding, same frozen-context mechanism) --
only the window-SELECTION strategy is new (tardiest-across-bays, not
release-time order), since this operates in REPAIR mode on a good incumbent
rather than constructing from empty.
"""
from __future__ import annotations

import sys
import time

sys.path.insert(0, "../claude_rolling_horizon")
import rolling_construct as rc  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _select_rich_window(assignments, blocks_data, win_size, exclude):
    """Anchor on the worst tardy blocks, then fill the rest of the window with
    NON-tardy neighbors whose time interval overlaps the anchors' occupied
    span -- these are the blocks that could be obstructing a tardy block's
    earlier entry (or exit) without being tardy themselves, so a tardy-only
    window can never move them out of the way. Matches the same "obstructor"
    concept _v95_core.py's ejection-chain pass already uses for single-block
    moves (_chain_obstructors), applied here to a joint CP-SAT window
    instead."""
    tardy = [bid for bid, a in assignments.items()
            if bid not in exclude and a["exit"] > blocks_data[bid]["due_date"]]
    if not tardy:
        return None
    tardy.sort(key=lambda b: -(assignments[b]["exit"] - blocks_data[b]["due_date"]))
    core = tardy[:max(1, win_size // 2)]
    lo = min(assignments[b]["entry"] for b in core)
    hi = max(assignments[b]["exit"] for b in core)
    core_set = set(core)
    fill = [bid for bid, a in assignments.items()
           if bid not in exclude and bid not in core_set
           and a["entry"] < hi and lo < a["exit"]]
    fill.sort(key=lambda b: -(min(assignments[b]["exit"], hi)
                              - max(assignments[b]["entry"], lo)))
    window = core + fill[:win_size - len(core)]
    if not window or not any(
            assignments[b]["exit"] > blocks_data[b]["due_date"] for b in window):
        return None
    return window


def _select_tardiest_window(assignments, blocks_data, win_size, exclude):
    """Tardiest win_size blocks NOT already in `exclude` (blocks whose current
    tardiest-window was already CP-SAT-confirmed unimprovable-in-place this
    run, so re-selecting them alone would just re-prove the same negative --
    move on to the next tier of tardy blocks instead of stopping at the first
    rejection)."""
    tardy_sorted = sorted(
        (kv for kv in assignments.items() if kv[0] not in exclude),
        key=lambda kv: -max(0.0, kv[1]["exit"] - blocks_data[kv[0]]["due_date"]))
    window = [bid for bid, _a in tardy_sorted[:win_size]]
    if not window or not any(
            assignments[b]["exit"] > blocks_data[b]["due_date"] for b in window):
        return None
    return window


def _frozen_context(assignments, blocks_data, window, nb, margin):
    """Frozen (non-window) blocks whose CURRENT time interval overlaps the
    window's plausible time range -- window blocks are tardy and CP-SAT can
    move their entry/exit, but the window's own release_time..due_date+margin
    span is a reasonable bound. Without this pruning, repair mode's frozen
    set is EVERY other block in the instance (unlike rolling_construct's
    forward-construction case, nothing here bounds it structurally), which
    measured as a Python-gate-building blowup large enough to exhaust the
    whole per-window budget before CP-SAT ever got to run (see ogc2026 SA/
    large-window-repair memory)."""
    window_set = set(window)
    lo = min(blocks_data[b]["release_time"] for b in window)
    hi = max(blocks_data[b]["due_date"] for b in window) + margin
    by_bay = [[] for _ in range(nb)]
    for bid, a in assignments.items():
        if bid in window_set:
            continue
        if a["exit"] <= lo or a["entry"] >= hi:
            continue
        blk = rc._blk(blocks_data, bid, a["x"], a["y"], a["orient_idx"])
        by_bay[a["bay_id"]].append((bid, blk, a["entry"], a["exit"]))
    return by_bay


def _attempt_window(prob_info, bays, blocks_data, assignments, window,
                    cands_per_bay, cpsat_t, w1, w3, margin):
    """Repair-mode candidate generation MUST seed each window block's own
    current (bay, x, y, orient) as a guaranteed candidate -- it is always
    still valid against the frozen set (it was valid against the full
    instance, including the window blocks now being freed, and removing
    blocks can only remove conflicts, never add one), so keeping every
    window block exactly where it is is always a trivially feasible CP-SAT
    solution. Without this, CP-SAT has to find an entirely new joint
    arrangement from freshly-generated bottom-left-fill positions with no
    guaranteed fallback -- measured as consistent "no solution found" even
    at small (10-18 block) windows with plenty of individual candidates per
    block, because the joint combination that already worked wasn't even in
    the search space (see ogc2026 SA/large-window-repair memory)."""
    nb = len(bays)
    frozen_by_bay = _frozen_context(assignments, blocks_data, window, nb, margin)
    cand = {}
    for b in window:
        cand[b] = {j: [] for j in range(nb)}
        cur = assignments[b]
        cand[b][cur["bay_id"]].append((cur["x"], cur["y"], cur["orient_idx"]))
        for j, bay in enumerate(bays):
            frozen_blocks = [f[1] for f in frozen_by_bay[j]]
            for c in rc._block_candidates(blocks_data, b, bay, frozen_blocks, cands_per_bay):
                if c not in cand[b][j]:
                    cand[b][j].append(c)
    horizon = max(a["exit"] for a in assignments.values()) + 1
    return rc._solve_window(blocks_data, bays, window, frozen_by_bay, cand,
                            horizon, cpsat_t, w1, w3)


def repair(prob_info: dict, sol: dict, deadline: float, win_size: int = 40,
          cands_per_bay: int = 4, cpsat_t: float = 40.0, max_rounds: int = 30,
          rich: bool = False):
    """Returns ({"operations": ...}, true_objective, n_accepted). `rich`:
    include temporally-overlapping non-tardy neighbors in the window (see
    _select_rich_window) instead of restricting it to tardy blocks only."""
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    w1, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w3"]
    select_window = _select_rich_window if rich else _select_tardiest_window

    rc0 = check_feasibility(prob_info, sol)
    assignments, bay_placed, bay_schedule, bay_loads = M._parse_solution(prob_info, sol)
    best_obj = rc0["objective"]
    accepted = 0
    exclude: set[int] = set()
    margin = 5 * max(b["processing_time"] for b in blocks_data)

    for _ in range(max_rounds):
        if time.monotonic() >= deadline - 2.0:
            break
        window = select_window(assignments, blocks_data, win_size, exclude)
        if window is None:
            print("[LargeRepair] no more tardy blocks outside the excluded set", flush=True)
            break
        budget = min(cpsat_t, deadline - time.monotonic())
        if budget < 2.0:
            break
        window_sol = _attempt_window(prob_info, bays, blocks_data, assignments,
                                     window, cands_per_bay, budget, w1, w3, margin)
        if window_sol is None:
            print(f"[LargeRepair] window unsolved (win={len(window)}) -- "
                  f"excluding and moving to the next tier", flush=True)
            exclude.update(window)
            continue
        trial = dict(assignments)
        trial.update(window_sol)
        trial_sol = {"operations": M._build_operations(trial)}
        rc_trial = check_feasibility(prob_info, trial_sol)
        if rc_trial["feasible"] and rc_trial["objective"] < best_obj - 1e-6:
            print(f"[LargeRepair] accepted (win={len(window)}): "
                  f"{best_obj:,.0f} -> {rc_trial['objective']:,.0f}", flush=True)
            best_obj = rc_trial["objective"]
            assignments = trial
            accepted += 1
            exclude.clear()  # the schedule changed -- re-consider everything
        else:
            print(f"[LargeRepair] rejected (win={len(window)}, obj would be "
                  f"{rc_trial.get('objective')}, feasible={rc_trial['feasible']}) -- "
                  f"excluding, moving to the next tier", flush=True)
            exclude.update(window)

    return {"operations": M._build_operations(assignments)}, best_obj, accepted
