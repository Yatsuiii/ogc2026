"""Real large-neighborhood search: sustained, randomized, non-exhausting CP-SAT
window repair on an already-converged incumbent.

`large_window_repair.py` (the shipped v112 pass) was NOT actually a large-
neighborhood search despite the name -- it deterministically swept the
current tardy pool once, permanently excluded any window that got rejected,
and stopped once that pool ran out (measured: ~10 rounds, using a fraction of
a 280s budget). A genuine LNS never gives up on a region and never stops
until the clock runs out: this module (1) never permanently excludes a
region -- a rejected window can be retried later with a FRESH randomized
candidate draw, since one narrow CP-SAT attempt (a handful of candidates per
block) failing doesn't mean the region has no headroom, it means that one
attempt didn't find it; (2) mixes tardy-anchored windows (exploitation) with
PURELY RANDOM windows anywhere in the schedule (exploration), since a fix
for one region can require moving blocks that aren't tardy at all; (3) runs
continuously for the full budget, not until some pool is exhausted.

Reuses the same validated CP-SAT window model and candidate-seeding fix as
large_window_repair.py (see that module and ogc2026_sa_reinsert_dead memory
for the "must seed the current position or CP-SAT can't find any solution"
finding) -- only the outer search strategy is different.
"""
from __future__ import annotations

import random
import sys
import time

sys.path.insert(0, "../claude_rolling_horizon")
import rolling_construct as rc  # noqa: E402
import _v95_core as M  # noqa: E402
import baseline_greedy as bg  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _randomized_block_candidates(blocks_data, bid, bay, frozen_blocks, cap, rng, pool_mult=3):
    """Like rolling_construct._block_candidates but returns a RANDOM SAMPLE of
    up to `cap` candidates from a larger pool -- deterministic generation
    always returns the identical set on repeat visits to the same region, so
    without this a "no improvement" result from one visit would be
    permanently uninformative about the whole region instead of just the one
    narrow slice of placement space that was actually tried."""
    pool = []
    seen = set()
    for oi in range(len(blocks_data[bid]["shape"])):
        bb = bg._block_bbox(blocks_data[bid], oi)
        if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key in seen:
                continue
            blk = rc._blk(blocks_data, bid, px, py, oi)
            if bay.contains_block(blk):
                seen.add(key)
                pool.append(key)
            if len(pool) >= cap * pool_mult:
                break
    if len(pool) <= cap:
        return pool
    return rng.sample(pool, cap)


def _select_window(assignments, blocks_data, win_size, rng, explore_frac,
                   at_risk_frac=0.3, at_risk_slack=10):
    """PROACTIVE variant: `at_risk_frac` of non-explore attempts anchor
    SPECIFICALLY on blocks that are still ON TIME but within `at_risk_slack`
    of their due date (excluding already-tardy blocks entirely), instead of
    the usual tardiest-first anchor. With 133/250 blocks already tardy on
    prob_38, a merged tardy+at-risk pool sorted together never actually
    reaches into the at-risk range within a small core window -- the tardy
    pool alone always fills it. This tests the at-risk pool on its own
    dedicated attempts so it actually gets a chance to matter, checking
    whether intervening before a block goes tardy finds headroom a
    reactive-only (tardy-anchored) search structurally cannot reach."""
    all_bids = list(assignments.keys())
    if rng.random() < explore_frac:
        return rng.sample(all_bids, min(win_size, len(all_bids)))
    if rng.random() < at_risk_frac:
        at_risk = [bid for bid, a in assignments.items()
                  if 0 <= blocks_data[bid]["due_date"] - a["exit"] < at_risk_slack]
        tardy = at_risk
    else:
        tardy = [bid for bid, a in assignments.items() if a["exit"] > blocks_data[bid]["due_date"]]
    if not tardy:
        return rng.sample(all_bids, min(win_size, len(all_bids)))
    tardy.sort(key=lambda b: blocks_data[b]["due_date"] - assignments[b]["exit"])
    core = tardy[:max(1, win_size // 2)]
    core_set = set(core)
    lo = min(assignments[b]["entry"] for b in core)
    hi = max(assignments[b]["exit"] for b in core)
    fill_pool = [bid for bid, a in assignments.items()
                if bid not in core_set and a["entry"] < hi and lo < a["exit"]]
    rng.shuffle(fill_pool)
    window = core + fill_pool[:win_size - len(core)]
    if len(window) < win_size:
        remaining = [b for b in all_bids if b not in set(window)]
        rng.shuffle(remaining)
        window += remaining[:win_size - len(window)]
    return window


def _frozen_context(assignments, blocks_data, window, nb, margin):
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


def _attempt_window(bays, blocks_data, assignments, window, cands_per_bay,
                    cpsat_t, w1, w3, margin, rng, pool_mult):
    nb = len(bays)
    frozen_by_bay = _frozen_context(assignments, blocks_data, window, nb, margin)
    cand = {}
    for b in window:
        cand[b] = {j: [] for j in range(nb)}
        cur = assignments[b]
        cand[b][cur["bay_id"]].append((cur["x"], cur["y"], cur["orient_idx"]))
        for j, bay in enumerate(bays):
            frozen_blocks = [f[1] for f in frozen_by_bay[j]]
            for c in _randomized_block_candidates(blocks_data, b, bay, frozen_blocks,
                                                  cands_per_bay, rng, pool_mult):
                if c not in cand[b][j]:
                    cand[b][j].append(c)
    horizon = max(a["exit"] for a in assignments.values()) + 1
    return rc._solve_window(blocks_data, bays, window, frozen_by_bay, cand,
                            horizon, cpsat_t, w1, w3)


def lns_repair(prob_info: dict, sol: dict, deadline: float, win_size: int = 18,
              cands_per_bay: int = 6, pool_mult: int = 3, cpsat_t: float = 8.0,
              explore_frac: float = 0.3, seed: int = 1):
    """Returns ({"operations": ...}, true_objective, accepted, attempts).
    Runs continuously until `deadline` -- no exhaustion condition."""
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    w1, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w3"]
    margin = 5 * max(b["processing_time"] for b in blocks_data)
    rng = random.Random(seed)

    rc0 = check_feasibility(prob_info, sol)
    assignments, _bp, _bs, _bl = M._parse_solution(prob_info, sol)
    best_obj = rc0["objective"]
    accepted = attempts = 0

    while time.monotonic() < deadline - 1.5:
        window = _select_window(assignments, blocks_data, win_size, rng, explore_frac)
        budget = min(cpsat_t, deadline - time.monotonic())
        if budget < 1.0:
            break
        window_sol = _attempt_window(bays, blocks_data, assignments, window,
                                     cands_per_bay, budget, w1, w3, margin, rng, pool_mult)
        attempts += 1
        if window_sol is None:
            continue
        trial = dict(assignments)
        trial.update(window_sol)
        trial_sol = {"operations": M._build_operations(trial)}
        rc_trial = check_feasibility(prob_info, trial_sol)
        if rc_trial["feasible"] and rc_trial["objective"] < best_obj - 1e-6:
            print(f"[LNS] accepted (attempt {attempts}): "
                  f"{best_obj:,.0f} -> {rc_trial['objective']:,.0f}", flush=True)
            best_obj = rc_trial["objective"]
            assignments = trial
            accepted += 1

    print(f"[LNS] done: attempts={attempts} accepted={accepted} "
          f"final={best_obj:,.0f}", flush=True)
    return {"operations": M._build_operations(assignments)}, best_obj, accepted, attempts
