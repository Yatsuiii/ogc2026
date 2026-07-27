"""Genuinely diverse full constructors for the v96 population experiment.

Each function builds a complete solution FROM EMPTY -- no incumbent, no repair-from-a-prior
state -- using the same placement kernel and C-accelerated slot search as v95's own baseline
(`bg._place_blocks` / `bg._find_earliest_slot`, patched to the C scan when `myalgorithm` has
been imported first). They differ from EDD-greedy (v95's own Phase 1) and from each other
structurally: in what decides INSERTION ORDER, and in one case what decides PLACEMENT SCORE,
not merely by random tie-breaking or sort-key noise on top of the same rule.

  1. min_slack   -- order by (due_date - release_time - processing_time) ascending: the
                    tightest-window (crane-critical) blocks go first, not the earliest-due.
  2. regret      -- order by a one-time static regret estimate (gap between the best and
                    second-best bay choice, scored against an EMPTY bay so it reflects the
                    block's own geometry/preference constraints, not current congestion):
                    the most placement-picky blocks go first.
  3. congestion  -- EDD order, like v95, but the placement SCORE is not the same function:
                    a windowed congestion price (workload already booked in each bay whose
                    schedule overlaps this block's [release, due] window) is added on top of
                    bg._placement_score, so blocks route away from bays that are getting
                    time-locally crowded, not just globally load-imbalanced.
  4. grasp       -- randomized: at each step every unplaced block gets a composite priority
                    (normalized slack + regret + current congestion), the top alpha-fraction
                    form a restricted candidate list, and the next block is drawn uniformly
                    from it, then placed with the congestion-aware scorer. Different rng
                    seeds give structurally different builds, not just noise on one build.

All four return a full checker-feasible `{"operations": ...}` solution (via bg._repair, the
same feasibility net baseline_greedy's own Phase 2 uses).
"""

from __future__ import annotations

import random
import time

import baseline_greedy as bg
from utils import Bay, Block


def _setup(prob_info: dict):
    bays_data = prob_info["bays"]
    blocks_data = prob_info["blocks"]
    n_bays = len(bays_data)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(bays_data)]
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]
    bay_placed: list[list] = [[] for _ in range(n_bays)]
    bay_schedule: list[list] = [[] for _ in range(n_bays)]
    bay_loads: list[float] = [0.0] * n_bays
    return bays, blocks_data, w1, w2, w3, bay_placed, bay_schedule, bay_loads


def _finish(prob_info, assignments, bays, blocks_data, w1, w2, w3) -> dict:
    sol = {"operations": bg._build_operations(list(assignments.values()))}
    assignments = bg._repair(prob_info, sol, assignments, bays, blocks_data,
                             w1, w2, w3, t_start=time.time(), timelimit=30.0)
    return {"operations": bg._build_operations(list(assignments.values()))}


def construct_min_slack(prob_info: dict) -> dict:
    bays, blocks_data, w1, w2, w3, bp, bs, bl = _setup(prob_info)
    order = sorted(range(len(blocks_data)),
                    key=lambda i: (blocks_data[i]["due_date"]
                                   - blocks_data[i]["release_time"]
                                   - blocks_data[i]["processing_time"]))
    assignments = bg._place_blocks(order, blocks_data, bays, bp, bs, bl,
                                   w1, w2, w3, forced_ids=set())
    return _finish(prob_info, assignments, bays, blocks_data, w1, w2, w3)


def _static_regret(prob_info: dict, bays: list[Bay]) -> dict[int, float]:
    """Best-vs-second-best bay score for each block, placed alone (empty bay, entry at
    release_time) -- a proxy for how geometrically/preferentially picky the block is,
    independent of current congestion (which is what makes this a construction-order
    heuristic, not a repeat of the congestion-priced scorer below)."""
    blocks_data = prob_info["blocks"]
    w1, w2, w3 = (prob_info["weights"][k] for k in ("w1", "w2", "w3"))
    bay_weights = [1.0] * len(bays)
    regret: dict[int, float] = {}
    for bi, bd in enumerate(blocks_data):
        prefs = bd["bay_preferences"]
        smax = max(prefs)
        scores = []
        for j, bay in enumerate(bays):
            best = None
            for oi in range(len(bd["shape"])):
                bb = bg._block_bbox(bd, oi)
                for cx, cy in bg._candidate_positions(bay.width, bay.height, [], bb):
                    blk = Block(block_id=bi, block_data=bd, x=cx, y=cy, orient_idx=oi)
                    if not bay.contains_block(blk):
                        continue
                    s = bg._placement_score(0.0, bd["workload"], [0.0] * len(bays), j,
                                            smax - prefs[j], bay_weights, w1, w2, w3,
                                            top_y=cy + bb[3])
                    if best is None or s < best:
                        best = s
            if best is not None:
                scores.append(best)
        scores.sort()
        regret[bi] = (scores[1] - scores[0]) if len(scores) > 1 else 0.0
    return regret


def construct_regret(prob_info: dict) -> dict:
    bays, blocks_data, w1, w2, w3, bp, bs, bl = _setup(prob_info)
    regret = _static_regret(prob_info, bays)
    order = sorted(range(len(blocks_data)),
                    key=lambda i: (-regret[i], blocks_data[i]["due_date"]))
    assignments = bg._place_blocks(order, blocks_data, bays, bp, bs, bl,
                                   w1, w2, w3, forced_ids=set())
    return _finish(prob_info, assignments, bays, blocks_data, w1, w2, w3)


def _window_congestion(j: int, r: float, due: float,
                       bay_schedule: list[list], blocks_data: list[dict],
                       bay_placed: list[list]) -> float:
    total = 0.0
    for blk, (e, x) in zip(bay_placed[j], bay_schedule[j]):
        if e < due and r < x:
            total += blocks_data[blk.block_id]["workload"]
    return total


def _place_one_priced(bi: int, blocks_data, bays, bay_placed, bay_schedule, bay_loads,
                      w1, w2, w3, bay_weights, price_weight: float) -> dict:
    blk_data = blocks_data[bi]
    r_time, due, proc = blk_data["release_time"], blk_data["due_date"], blk_data["processing_time"]
    workload, prefs = blk_data["workload"], blk_data["bay_preferences"]
    smax = max(prefs)
    best_score, best_placement = float("inf"), None
    for j, bay in enumerate(bays):
        pen = smax - prefs[j]
        congestion = _window_congestion(j, r_time, due, bay_schedule, blocks_data, bay_placed)
        for oi in range(len(blk_data["shape"])):
            bb = bg._block_bbox(blk_data, oi)
            for cx, cy in bg._candidate_positions(bay.width, bay.height, bay_placed[j], bb):
                blk = Block(block_id=bi, block_data=blk_data, x=cx, y=cy, orient_idx=oi)
                if not bay.contains_block(blk):
                    continue
                entry, ex = bg._find_earliest_slot(blk, bay, bay_placed[j], bay_schedule[j],
                                                    r_time, proc)
                if entry is None:
                    continue
                tardiness = max(0.0, ex - due)
                score = bg._placement_score(tardiness, workload, bay_loads, j, pen,
                                            bay_weights, w1, w2, w3, top_y=cy + bb[3])
                score += price_weight * congestion
                if score < best_score:
                    best_score = score
                    best_placement = (j, cx, cy, oi, entry, ex)
    if best_placement is None:
        best_placement = bg._force_place(bi, blocks_data, bays, bay_schedule, prefs)
    j, cx, cy, oi, entry, ex = best_placement
    final_blk = Block(block_id=bi, block_data=blk_data, x=cx, y=cy, orient_idx=oi)
    bay_placed[j].append(final_blk)
    bay_schedule[j].append((entry, ex))
    bay_loads[j] += workload
    return {"block_id": bi, "bay_id": j, "x": int(round(cx)), "y": int(round(cy)),
            "orient_idx": oi, "entry_time": int(round(entry)), "exit_time": int(round(ex))}


def construct_congestion(prob_info: dict, price_weight: float = 0.5) -> dict:
    bays, blocks_data, w1, w2, w3, bp, bs, bl = _setup(prob_info)
    bay_weights = [1.0] * len(bays)
    order = sorted(range(len(blocks_data)),
                    key=lambda i: (blocks_data[i]["due_date"], blocks_data[i]["processing_time"]))
    assignments = {}
    for bi in order:
        assignments[bi] = _place_one_priced(bi, blocks_data, bays, bp, bs, bl,
                                            w1, w2, w3, bay_weights, price_weight)
    return _finish(prob_info, assignments, bays, blocks_data, w1, w2, w3)


def construct_grasp(prob_info: dict, seed: int, alpha: float = 0.3,
                    price_weight: float = 0.3) -> dict:
    bays, blocks_data, w1, w2, w3, bp, bs, bl = _setup(prob_info)
    bay_weights = [1.0] * len(bays)
    rng = random.Random(seed)
    regret = _static_regret(prob_info, bays)
    n = len(blocks_data)
    slack_range = max(1e-6, max(bd["due_date"] - bd["release_time"] - bd["processing_time"]
                                for bd in blocks_data)
                       - min(bd["due_date"] - bd["release_time"] - bd["processing_time"]
                            for bd in blocks_data))
    regret_range = max(1e-6, max(regret.values()) - min(regret.values()))
    remaining = list(range(n))
    assignments = {}
    while remaining:
        priorities = []
        for bi in remaining:
            bd = blocks_data[bi]
            slack = bd["due_date"] - bd["release_time"] - bd["processing_time"]
            norm_slack = 1.0 - (slack - min(
                blocks_data[k]["due_date"] - blocks_data[k]["release_time"]
                - blocks_data[k]["processing_time"] for k in remaining)) / slack_range
            norm_regret = regret[bi] / regret_range
            priorities.append((0.5 * norm_slack + 0.5 * norm_regret, bi))
        priorities.sort(key=lambda t: -t[0])
        rcl_size = max(1, int(len(priorities) * alpha))
        pick = rng.choice(priorities[:rcl_size])[1]
        assignments[pick] = _place_one_priced(pick, blocks_data, bays, bp, bs, bl,
                                              w1, w2, w3, bay_weights, price_weight)
        remaining.remove(pick)
    return _finish(prob_info, assignments, bays, blocks_data, w1, w2, w3)
