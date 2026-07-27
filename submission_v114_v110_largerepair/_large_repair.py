"""Large-neighborhood-search multi-bay CP-SAT repair on an already-converged
incumbent.

Runs continuously for the full budget doing hundreds of randomized window
attempts: mixes tardy-anchored windows (exploitation) with PURELY RANDOM
windows anywhere in the schedule (exploration, since a fix for one region can
require moving blocks that aren't tardy at all), and NEVER permanently gives
up on a region -- a rejected window can be retried later with a fresh
randomized candidate draw, since one narrow CP-SAT attempt (a handful of
candidates per block) failing means that one attempt found no headroom, not
that the region has none. An earlier version deterministically swept the
current tardy pool once, excluded any window that got rejected, and stopped
once the pool ran out (~10 rounds on a 280s budget) -- validated 3x weaker
than this sustained version on prob_26 (-0.44% vs -1.45%, identical starting
incumbent, identical total budget) because it wasn't actually searching, it
was doing one deterministic pass and quitting.

Reuses the validated multi-bay CP-SAT window model from _cpsat_window.py
(pairwise crane/collision encoding proven correct against the grader's exact
Stage-5 chronological replay).

Correctness note: candidate generation MUST seed each window block's own
CURRENT (bay, x, y, orient) as a guaranteed candidate. It is always still
valid against the frozen set (valid against the full instance before, and
removing blocks can only remove conflicts, never add one), so keeping every
window block exactly where it is is always a trivially feasible fallback.
Without this, CP-SAT has to find an entirely new joint arrangement from
freshly-generated candidates with no guaranteed fallback -- measured as
consistent "no solution found" even at small windows with plenty of
individual per-block candidates, because the joint combination that already
worked wasn't in the search space at all.

Contract: repair() mutates nothing in place and only ever returns a result
at least as good as the input -- every window solve is verified through the
full check_feasibility before being kept, and rejected outright otherwise.
"""
from __future__ import annotations

import random
import time

import baseline_greedy as bg
import _v95_core as M
from _cpsat_window import _solve_window
from cpsat_repair import _HAVE_ORTOOLS, _blk
from utils import Bay, check_feasibility


def _randomized_block_candidates(blocks_data, bid, bay, frozen_blocks, cap, rng, pool_mult=3):
    """Like _cpsat_window._block_candidates but returns a RANDOM SAMPLE of up
    to `cap` candidates from a larger pool -- deterministic generation always
    returns the identical set on repeat visits to the same region, so without
    this a "no improvement" result from one visit would be permanently
    uninformative about the whole region instead of just the one narrow slice
    of placement space that was actually tried."""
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
            blk = _blk(blocks_data, bid, px, py, oi)
            if bay.contains_block(blk):
                seen.add(key)
                pool.append(key)
            if len(pool) >= cap * pool_mult:
                break
    if len(pool) <= cap:
        return pool
    return rng.sample(pool, cap)


def _richest_window(assignments, blocks_data, win_size, rng=None):
    """Deterministic (unless `rng` given, then shuffled) tardy-anchored
    window: worst tardy blocks plus temporally-overlapping non-tardy
    obstructors. The single richest, most-reliable window -- tried first,
    unshuffled, so a short budget still gets the same strong immediate
    result a purely deterministic sweep would find, before randomized
    exploration takes over for depth."""
    all_bids = list(assignments.keys())
    tardy = [bid for bid, a in assignments.items() if a["exit"] > blocks_data[bid]["due_date"]]
    if not tardy:
        return (rng.sample if rng else random.sample)(all_bids, min(win_size, len(all_bids)))
    tardy.sort(key=lambda b: -(assignments[b]["exit"] - blocks_data[b]["due_date"]))
    core = tardy[:max(1, win_size // 2)]
    core_set = set(core)
    lo = min(assignments[b]["entry"] for b in core)
    hi = max(assignments[b]["exit"] for b in core)
    fill_pool = [bid for bid, a in assignments.items()
                if bid not in core_set and a["entry"] < hi and lo < a["exit"]]
    if rng:
        rng.shuffle(fill_pool)
    window = core + fill_pool[:win_size - len(core)]
    if len(window) < win_size:
        remaining = [b for b in all_bids if b not in set(window)]
        (rng.shuffle if rng else random.shuffle)(remaining)
        window += remaining[:win_size - len(window)]
    return window


def _select_window(assignments, blocks_data, win_size, rng, explore_frac):
    all_bids = list(assignments.keys())
    if rng.random() < explore_frac:
        return rng.sample(all_bids, min(win_size, len(all_bids)))
    return _richest_window(assignments, blocks_data, win_size, rng)


def _frozen_context(assignments, blocks_data, window, nb, margin):
    """Frozen (non-window) blocks whose CURRENT time interval overlaps the
    window's plausible time range. Without this pruning, the frozen set is
    EVERY other block in the instance, which measured as a Python-gate-
    building blowup large enough to exhaust the whole per-window budget
    before CP-SAT ever got to run."""
    window_set = set(window)
    lo = min(blocks_data[b]["release_time"] for b in window)
    hi = max(blocks_data[b]["due_date"] for b in window) + margin
    by_bay = [[] for _ in range(nb)]
    for bid, a in assignments.items():
        if bid in window_set:
            continue
        if a["exit"] <= lo or a["entry"] >= hi:
            continue
        blk = _blk(blocks_data, bid, a["x"], a["y"], a["orient_idx"])
        by_bay[a["bay_id"]].append((bid, blk, a["entry"], a["exit"]))
    return by_bay


def _attempt_window(bays, blocks_data, assignments, window, cands_per_bay,
                    cpsat_t, w1, w3, margin, rng, pool_mult):
    nb = len(bays)
    frozen_by_bay = _frozen_context(assignments, blocks_data, window, nb, margin)
    # Every block in the window scans against the same frozen geometry.  Build
    # these lists once rather than repeatedly rebuilding them in the inner
    # block-by-bay loop.
    frozen_blocks_by_bay = [[item[1] for item in frozen]
                            for frozen in frozen_by_bay]
    cand = {}
    for b in window:
        cand[b] = {j: [] for j in range(nb)}
        cand_seen = {j: set() for j in range(nb)}
        cur = assignments[b]
        current = (cur["x"], cur["y"], cur["orient_idx"])
        cand[b][cur["bay_id"]].append(current)
        cand_seen[cur["bay_id"]].add(current)
        for j, bay in enumerate(bays):
            for c in _randomized_block_candidates(blocks_data, b, bay,
                                                  frozen_blocks_by_bay[j],
                                                  cands_per_bay, rng, pool_mult):
                if c not in cand_seen[j]:
                    cand[b][j].append(c)
                    cand_seen[j].add(c)
    horizon = max(a["exit"] for a in assignments.values()) + 1
    return _solve_window(blocks_data, bays, window, frozen_by_bay, cand,
                         horizon, cpsat_t, w1, w3)


def repair(prob_info: dict, sol: dict, deadline: float, win_size: int = 18,
          cands_per_bay: int = 6, pool_mult: int = 3, cpsat_t: float = 8.0,
          explore_frac: float = 0.3, seed: int = 1):
    """Returns ({"operations": ...}, true_objective, n_accepted). Validated
    (research/claude_sa_reinsert/) real, consistent improvement on the
    dense/gated instance class: prob_26 -1.45%, prob_38 -0.50% (starting from
    each instance's own converged core-engine incumbent). Strict-improvement-
    only and feasibility-gated throughout, so it can never make the input
    worse -- safe to run unconditionally within its budget. Runs continuously
    until `deadline`, not until some pool is exhausted."""
    if not _HAVE_ORTOOLS:
        return sol, None, 0
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    w1, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w3"]
    margin = 5 * max(b["processing_time"] for b in blocks_data)
    rng = random.Random(seed)

    rc0 = check_feasibility(prob_info, sol)
    if not rc0["feasible"]:
        return sol, None, 0
    assignments, _bp, _bs, _bl = M._parse_solution(prob_info, sol)
    best_obj = rc0["objective"]
    accepted = 0
    first = True

    while time.monotonic() < deadline - 1.5:
        # First attempt is the deterministic richest tardy-anchored window (no
        # shuffling) -- guarantees a short budget still gets at least as strong
        # an immediate result as a purely deterministic sweep would, before
        # randomized exploration takes over for depth on any time left.
        window = (_richest_window(assignments, blocks_data, win_size) if first
                  else _select_window(assignments, blocks_data, win_size, rng, explore_frac))
        first = False
        budget = min(cpsat_t, deadline - time.monotonic())
        if budget < 1.0:
            break
        window_sol = _attempt_window(bays, blocks_data, assignments, window,
                                     cands_per_bay, budget, w1, w3, margin, rng, pool_mult)
        if window_sol is None:
            continue
        trial = dict(assignments)
        trial.update(window_sol)
        trial_sol = {"operations": M._build_operations(trial)}
        rc_trial = check_feasibility(prob_info, trial_sol)
        if rc_trial["feasible"] and rc_trial["objective"] < best_obj - 1e-6:
            print(f"[LargeRepair] accepted: {best_obj:,.0f} -> "
                  f"{rc_trial['objective']:,.0f}", flush=True)
            best_obj = rc_trial["objective"]
            assignments = trial
            accepted += 1

    return {"operations": M._build_operations(assignments)}, best_obj, accepted
