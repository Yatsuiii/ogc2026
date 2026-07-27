"""Rolling exact spatial-temporal LNS over a converged submission incumbent.

The production engine moves one or two blocks at a time.  This probe selects a
tardy block, the blocks occupying its on-time window, and nearby tardy blocks;
those blocks jointly choose bay, placement, and entry time in CP-SAT while every
other assignment stays frozen.  Every accepted move is checked by the organizer
checker before it becomes the next incumbent.

Usage:
  python dev/joint_lns_probe.py INSTANCE SOLUTION [seconds] [window] [candidates]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.environ.get("SUB", os.path.join(ROOT, "archive/submissions/submission_v81"))
if SUB not in sys.path:
    sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
from cpsat_repair import _Cmp, _KEYS, _pair_conds  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402

SC = 10_000


def _load_assignments(prob: dict, solution_path: str) -> tuple[dict, float]:
    solution = json.load(open(solution_path))
    # dev/run_one.py serializes with sort_keys=True, which lexicographically
    # reorders numeric operation times. Parse the records, then rebuild them in
    # the checker's required numeric order before validating.
    assignments, _, _, _ = M._parse_solution(prob, solution)
    result = check_feasibility(prob, {"operations": M._build_operations(assignments)})
    if not result["feasible"]:
        raise ValueError(f"input solution is infeasible at stage {result['stage']}")
    return assignments, float(result["objective"])


def _block_area(block: dict) -> float:
    layers = block["shape"][0]["layers"]
    if not layers or not layers[0]:
        return 0.0
    points = layers[0]
    return abs(sum(points[i][0] * points[(i + 1) % len(points)][1]
                   - points[(i + 1) % len(points)][0] * points[i][1]
                   for i in range(len(points))) / 2.0)


def _overlap_len(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def _temporal_rank(prob: dict, assignments: dict, seed: int) -> list[int]:
    """Fallback ranking for blocks sharing the seed's current/feasible window."""
    blocks = prob["blocks"]
    sb = blocks[seed]
    latest = max(sb["release_time"], sb["due_date"] - sb["processing_time"])
    target = (latest, latest + sb["processing_time"])
    seed_bay = assignments[seed]["bay_id"]

    ranked = []
    for bid, a in assignments.items():
        if bid == seed:
            continue
        b = blocks[bid]
        current_overlap = _overlap_len(target[0], target[1], a["entry"], a["exit"])
        possible_overlap = _overlap_len(
            sb["release_time"], sb["due_date"], b["release_time"], b["due_date"])
        tardiness = max(0, a["exit"] - b["due_date"])
        same_bay = int(a["bay_id"] == seed_bay)
        active = int(current_overlap > 0)
        related = int(possible_overlap > 0)
        # Actual on-time-window occupants come first, then tardy temporal peers.
        key = (active, same_bay, min(tardiness, 100), related,
               current_overlap * max(1.0, _block_area(b)), _block_area(b))
        ranked.append((key, bid))
    ranked.sort(reverse=True)
    return [bid for _, bid in ranked]


def _placed_by_bay(prob: dict, assignments: dict) -> tuple[list[Bay], list[list[Block]], list[list[tuple]]]:
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob["bays"])]
    placed = [[] for _ in bays]
    aabbs = [[] for _ in bays]
    for bid, a in assignments.items():
        block = Block(bid, prob["blocks"][bid], int(a["x"]), int(a["y"]), a["orient_idx"])
        placed[a["bay_id"]].append(block)
        aabbs[a["bay_id"]].append(block.bounding_rect())
    return bays, placed, aabbs


def _grid_pool(prob: dict, assignments: dict, bid: int, bay: Bay, bay_id: int):
    """Diverse in-bounds placements ranked against temporally relevant occupants."""
    data = prob["blocks"][bid]
    relevant = []
    for other, a in assignments.items():
        if other == bid or a["bay_id"] != bay_id:
            continue
        other_data = prob["blocks"][other]
        if _overlap_len(data["release_time"], data["due_date"],
                        other_data["release_time"], other_data["due_date"]) > 0:
            relevant.append(Block(other, other_data, int(a["x"]), int(a["y"]),
                                  a["orient_idx"]).bounding_rect())

    pool = []
    for oi in range(len(data["shape"])):
        x0, y0, x1, y1 = M.bg._block_bbox(data, oi)
        lo_x, hi_x = math.ceil(-x0), math.floor(bay.width - x1)
        lo_y, hi_y = math.ceil(-y0), math.floor(bay.height - y1)
        if lo_x > hi_x or lo_y > hi_y:
            continue
        step_x = max(1, (hi_x - lo_x) // 7)
        step_y = max(1, (hi_y - lo_y) // 7)
        xs = sorted(set(range(lo_x, hi_x + 1, step_x)) | {lo_x, hi_x})
        ys = sorted(set(range(lo_y, hi_y + 1, step_y)) | {lo_y, hi_y})
        for x in xs:
            for y in ys:
                block = Block(bid, data, x, y, oi)
                if not bay.contains_block(block):
                    continue
                box = block.bounding_rect()
                overlaps = sum(1 for other_box in relevant
                               if M._aabb_overlap(box, other_box))
                pool.append((overlaps, x, y, oi))
    return pool


def _diverse_grid(pool, selected, limit, bay: Bay):
    """Take low-overlap grid points while spreading them across bay/orientation."""
    out = []
    remaining = list(pool)
    while remaining and len(out) < limit:
        min_overlap = min(row[0] for row in remaining)
        band = [row for row in remaining if row[0] == min_overlap]
        if not selected and not out:
            chosen = band[0]
        else:
            anchors = selected + [(x, y, oi) for _, x, y, oi in out]

            def separation(row):
                _, x, y, oi = row
                return min(((x - ax) / max(1, bay.width)) ** 2
                           + ((y - ay) / max(1, bay.height)) ** 2
                           + (0.25 if oi != aoi else 0.0)
                           for ax, ay, aoi in anchors)

            chosen = max(band, key=separation)
        out.append(chosen)
        remaining.remove(chosen)
    return [(x, y, oi) for _, x, y, oi in out]


def _candidate_set(prob: dict, assignments: dict, movers: list[int], per_bay: int):
    """Candidate (bay, x, y, orientation) placements, always including incumbent."""
    blocks = prob["blocks"]
    bays, placed, aabbs = _placed_by_bay(prob, assignments)
    candidates: dict[int, dict[int, list[tuple[int, int, int]]]] = {}
    for bid in movers:
        candidates[bid] = {j: [] for j in range(len(bays))}
        old = assignments[bid]
        old_key = (int(old["x"]), int(old["y"]), int(old["orient_idx"]))
        candidates[bid][old["bay_id"]].append(old_key)
        for j, bay in enumerate(bays):
            seen = set(candidates[bid][j])
            # Reserve most of the pool for positions the production engine does
            # not normally inspect. Keep a few orientation-balanced engine
            # positions because they are strong feasibility anchors.
            engine_by_orient = []
            for oi in range(len(blocks[bid]["shape"])):
                bb = M.bg._block_bbox(blocks[bid], oi)
                if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
                    engine_by_orient.append([])
                    continue
                generated = M._gen_candidates(bay, placed[j], aabbs[j], bb)
                engine_by_orient.append([(int(x), int(y), oi) for x, y in generated])
            engine_quota = min(3, max(1, per_bay // 3))
            round_index = 0
            while len(candidates[bid][j]) < engine_quota and any(engine_by_orient):
                oi = round_index % max(1, len(engine_by_orient))
                round_index += 1
                if not engine_by_orient[oi]:
                    continue
                x, y, orient = engine_by_orient[oi].pop(0)
                key = (x, y, orient)
                if key in seen:
                    continue
                candidate = Block(bid, blocks[bid], key[0], key[1], key[2])
                if bay.contains_block(candidate):
                    seen.add(key)
                    candidates[bid][j].append(key)

            grid = _diverse_grid(_grid_pool(prob, assignments, bid, bay, j),
                                 candidates[bid][j], per_bay - len(candidates[bid][j]), bay)
            for key in grid:
                if key in seen:
                    continue
                seen.add(key)
                candidates[bid][j].append(key)
                if len(candidates[bid][j]) >= per_bay:
                    break

            # Fill any holes from the remaining engine-generated positions.
            for generated in engine_by_orient:
                for x, y, oi in generated:
                    if len(candidates[bid][j]) >= per_bay:
                        break
                    key = (int(x), int(y), oi)
                    if key in seen:
                        continue
                    candidate = Block(bid, blocks[bid], key[0], key[1], key[2])
                    if bay.contains_block(candidate):
                        seen.add(key)
                        candidates[bid][j].append(key)
    return bays, candidates


def _causal_neighborhood(prob: dict, assignments: dict, seed: int, cap: int,
                         per_bay: int) -> tuple[list[int], list[tuple[int, int]]]:
    """Find the blocks that actually invalidate candidate on-time seed placements.

    Feasibility is pairwise, so checking the seed against each frozen block
    independently identifies the exact crane/collision obstruction closure.
    """
    blocks = prob["blocks"]
    scan_cap = max(12, 2 * per_bay)
    bays, candidates = _candidate_set(prob, assignments, [seed], scan_cap)
    seed_data = blocks[seed]
    first = int(seed_data["release_time"])
    last = max(first, int(seed_data["due_date"] - seed_data["processing_time"]))
    entries = sorted({first, last, (first + last) // 2})
    counts: dict[int, int] = {}
    for j in range(len(bays)):
        for x, y, oi in candidates[seed][j]:
            for entry in entries:
                trial = {"block_id": seed, "bay_id": j, "x": x, "y": y,
                         "orient_idx": oi, "entry": entry,
                         "exit": entry + int(seed_data["processing_time"])}
                for frozen, frozen_a in assignments.items():
                    if frozen == seed or frozen_a["bay_id"] != j:
                        continue
                    if not M._incr_feasible_insert(prob, bays, {frozen: frozen_a}, seed, trial):
                        counts[frozen] = counts.get(frozen, 0) + 1

    # Most universal blockers first. Reserve a few slots for other tardy peers,
    # which lets the model trade tardiness rather than optimizing only one seed.
    blocker_order = sorted(counts, key=lambda b: (counts[b], _block_area(blocks[b])),
                           reverse=True)
    movers = [seed]
    blocker_budget = max(1, cap - 5)
    movers.extend(blocker_order[:blocker_budget])
    tardy = sorted((b for b, a in assignments.items()
                    if b != seed and a["exit"] > blocks[b]["due_date"]),
                   key=lambda b: assignments[b]["exit"] - blocks[b]["due_date"],
                   reverse=True)
    for b in tardy + _temporal_rank(prob, assignments, seed):
        if b not in movers:
            movers.append(b)
        if len(movers) >= cap:
            break
    top = [(b, counts[b]) for b in blocker_order[:8]]
    return movers, top


def _gate(model, choice, active):
    model.AddBoolOr([v.Not() for v in choice] + [v.Not() for v in active])


def _flags(bay: Bay, left: Block, right: Block):
    """Fast conservative geometry used by the v81 engine."""
    return (bool(M._fast_collisions(bay, [left, right])),
            bool(M._fast_entry(bay, [right], left, fast=True)),
            bool(M._fast_entry(bay, [left], right, fast=True)),
            bool(M._fast_exit(bay, [left, right], left, fast=True)),
            bool(M._fast_exit(bay, [left, right], right, fast=True)))


def _add_mover_pair(model, cmp, prob, bays, candidates, pick, ent, ext, b, c):
    cond = _pair_conds(cmp, ent[b], ext[b], b, ent[c], ext[c], c)
    for j, bay in enumerate(bays):
        for bi, bp in enumerate(candidates[b][j]):
            left = Block(b, prob["blocks"][b], *bp)
            for ci, cp in enumerate(candidates[c][j]):
                right = Block(c, prob["blocks"][c], *cp)
                for flag, key in zip(_flags(bay, left, right), _KEYS):
                    if flag:
                        _gate(model, [pick[b, j, bi], pick[c, j, ci]], cond[key])


def _add_frozen_pairs(model, cmp, prob, bays, assignments, mover_set,
                      candidates, pick, ent, ext, b):
    for j, bay in enumerate(bays):
        for bi, bp in enumerate(candidates[b][j]):
            moving = Block(b, prob["blocks"][b], *bp)
            lit = pick[b, j, bi]
            for f, fa in assignments.items():
                if f in mover_set or fa["bay_id"] != j:
                    continue
                frozen = Block(f, prob["blocks"][f], int(fa["x"]), int(fa["y"]), fa["orient_idx"])
                cond = _pair_conds(cmp, ent[b], ext[b], b,
                                   int(fa["entry"]), int(fa["exit"]), f)
                for flag, key in zip(_flags(bay, moving, frozen), _KEYS):
                    if flag:
                        _gate(model, [lit], cond[key])


def _add_objective(model, prob, assignments, movers, candidates, pick, ext):
    blocks = prob["blocks"]
    nb = len(prob["bays"])
    mover_set = set(movers)
    w1, w2, w3 = (int(prob["weights"][k]) for k in ("w1", "w2", "w3"))

    fixed_tard = sum(max(0, int(a["exit"]) - int(blocks[b]["due_date"]))
                     for b, a in assignments.items() if b not in mover_set)
    tard = []
    horizon = max(int(a["exit"]) for a in assignments.values()) + max(
        int(b["processing_time"]) for b in blocks) + 1
    for b in movers:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ext[b] - int(blocks[b]["due_date"]), 0])
        tard.append(t)

    areas = [d["width"] * d["height"] for d in prob["bays"]]
    avg_area = sum(areas) / nb
    factors = [avg_area / area for area in areas]
    fixed_load = [sum(blocks[b]["workload"] for b, a in assignments.items()
                      if b not in mover_set and a["bay_id"] == j) for j in range(nb)]
    max_load = int(sum(b["workload"] for b in blocks) * max(factors) * SC) + 1
    loads = []
    for j in range(nb):
        load = model.NewIntVar(0, max_load, f"load_{j}")
        terms = [round(factors[j] * fixed_load[j] * SC)]
        terms.extend(round(factors[j] * blocks[b]["workload"] * SC) * pick[b, j, ci]
                     for b in movers for ci in range(len(candidates[b][j])))
        model.Add(load == sum(terms))
        loads.append(load)
    z2_scaled = model.NewIntVar(0, max_load, "z2_scaled")
    for a in range(nb):
        for b in range(nb):
            if a != b:
                model.Add(z2_scaled >= loads[a] - loads[b])
    z2 = model.NewIntVar(0, max_load // SC + 1, "z2")
    model.AddDivisionEquality(z2, z2_scaled, SC)

    fixed_pref = sum(max(blocks[b]["bay_preferences"])
                     - blocks[b]["bay_preferences"][a["bay_id"]]
                     for b, a in assignments.items() if b not in mover_set)
    pref_terms = [fixed_pref]
    for b in movers:
        prefs = blocks[b]["bay_preferences"]
        best = max(prefs)
        pref_terms.extend((best - prefs[j]) * pick[b, j, ci]
                          for j in range(nb) for ci in range(len(candidates[b][j])))
    objective = w1 * (fixed_tard + sum(tard)) + w2 * z2 + w3 * sum(pref_terms)
    model.Minimize(objective)
    return objective


def _inject_source(candidates, source, per_bay):
    if not source:
        return
    for b, a in source.items():
        if b not in candidates:
            continue
        j = a["bay_id"]
        key = (int(a["x"]), int(a["y"]), int(a["orient_idx"]))
        if key in candidates[b][j]:
            continue
        # Preserve the incumbent at index 0 in its bay; the coherent repack is
        # the next-most-important choice and displaces a generic grid point.
        candidates[b][j].insert(1 if candidates[b][j] else 0, key)
        del candidates[b][j][per_bay:]


def _solve(prob, assignments, movers, per_bay, seconds, source=None,
           force_ontime=None, force_bid=None, force_delta=0,
           skip_frozen=False):
    start = time.monotonic()
    bays, candidates = _candidate_set(prob, assignments, movers, per_bay)
    _inject_source(candidates, source, per_bay)
    if any(not any(candidates[b][j] for j in range(len(bays))) for b in movers):
        return None, "no-candidate", 0.0

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    horizon = max(int(a["exit"]) for a in assignments.values()) + max(
        int(b["processing_time"]) for b in prob["blocks"]) + 1
    pick, ent, ext = {}, {}, {}
    for b in movers:
        opts = []
        for j in range(len(bays)):
            for ci in range(len(candidates[b][j])):
                pick[b, j, ci] = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                opts.append(pick[b, j, ci])
        model.AddExactlyOne(opts)
        data = prob["blocks"][b]
        ent[b] = model.NewIntVar(int(data["release_time"]), horizon, f"e_{b}")
        ext[b] = model.NewIntVar(int(data["release_time"] + data["processing_time"]),
                                 horizon, f"x_{b}")
        model.Add(ext[b] == ent[b] + int(data["processing_time"]))
        if b == force_ontime:
            model.Add(ext[b] <= int(data["due_date"]))
        elif force_delta > 0 and b == force_bid:
            model.Add(ext[b] <= int(assignments[b]["exit"] - force_delta))

    mover_set = set(movers)
    for i, b in enumerate(movers):
        if not skip_frozen:
            _add_frozen_pairs(model, cmp, prob, bays, assignments, mover_set,
                              candidates, pick, ent, ext, b)
        for c in movers[i + 1:]:
            _add_mover_pair(model, cmp, prob, bays, candidates, pick, ent, ext, b, c)

    objective = _add_objective(
        model, prob, assignments, movers, candidates, pick, ext)
    cutoff = int(os.environ.get("LNS_CUTOFF", "0"))
    if cutoff > 0:
        model.Add(objective <= cutoff)
    hint_source = source if os.environ.get("LNS_HINT_SOURCE", "0") == "1" else None
    for b in movers:
        old = assignments[b]
        hinted = hint_source.get(b, old) if hint_source else old
        hint_index = None
        hint_key = (int(hinted["x"]), int(hinted["y"]), int(hinted["orient_idx"]))
        for ci, pos in enumerate(candidates[b][hinted["bay_id"]]):
            if pos == hint_key:
                hint_index = (hinted["bay_id"], ci)
                break
        for j in range(len(bays)):
            for ci in range(len(candidates[b][j])):
                model.AddHint(pick[b, j, ci], int(hint_index == (j, ci)))
        hinted_entry = int(hinted.get("entry", old["entry"]))
        if b == force_ontime:
            hinted_entry = max(int(prob["blocks"][b]["release_time"]),
                               int(prob["blocks"][b]["due_date"]
                                   - prob["blocks"][b]["processing_time"]))
        elif force_delta > 0 and b == force_bid:
            hinted_entry = max(int(prob["blocks"][b]["release_time"]),
                               hinted_entry - force_delta)
        model.AddHint(ent[b], hinted_entry)

    build = time.monotonic() - start
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, seconds - build)
    solver.parameters.num_search_workers = int(os.environ.get("LNS_WORKERS", "8"))
    solver.parameters.random_seed = int(os.environ.get("LNS_SEED", "1"))
    if os.environ.get("LNS_ONLY", "0") == "1":
        solver.parameters.use_lns_only = True
        solver.parameters.randomize_search = True
        solver.parameters.repair_hint = True
        solver.parameters.hint_conflict_limit = 1000
    elif hint_source:
        solver.parameters.repair_hint = True
        solver.parameters.hint_conflict_limit = 10_000
    status = solver.Solve(model)
    tag = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, f"{tag} build={build:.1f}s", time.monotonic() - start

    out = {b: dict(a) for b, a in assignments.items()}
    for b in movers:
        for j in range(len(bays)):
            for ci, (x, y, oi) in enumerate(candidates[b][j]):
                if solver.Value(pick[b, j, ci]):
                    entry = int(solver.Value(ent[b]))
                    out[b] = {"block_id": b, "bay_id": j, "x": x, "y": y,
                              "orient_idx": oi, "entry": entry,
                              "exit": entry + int(prob["blocks"][b]["processing_time"])}
                    break
    return out, (f"{tag} build={build:.1f}s obj={solver.ObjectiveValue():.0f} "
                 f"bound={solver.BestObjectiveBound():.0f}"), time.monotonic() - start


def _slice_group(prob: dict, assignments: dict, seed: int):
    data = prob["blocks"][seed]
    target = max(int(data["release_time"]),
                 int(data["due_date"] - data["processing_time"]))
    target_end = target + int(data["processing_time"])
    point = [b for b, a in assignments.items() if a["entry"] <= target < a["exit"]]
    span = [b for b, a in assignments.items()
            if a["entry"] < target_end and target < a["exit"]]
    if seed not in point:
        point.append(seed)
    if seed not in span:
        span.append(seed)
    return target, point, span


def _static_repack(prob: dict, assignments: dict, group: list[int], target: int,
                   per_bay: int, seconds: float):
    """Jointly pack and schedule every block present at a bottleneck time."""
    start = time.monotonic()
    bays, candidates = _candidate_set(prob, assignments, group, per_bay)
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    pick = {}
    ent, ext = {}, {}
    for b in group:
        opts = []
        for j in range(len(bays)):
            for ci in range(len(candidates[b][j])):
                pick[b, j, ci] = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                opts.append(pick[b, j, ci])
        model.AddExactlyOne(opts)
        data = prob["blocks"][b]
        ent[b] = model.NewIntVar(int(data["release_time"]), target, f"e_{b}")
        ext[b] = model.NewIntVar(target + 1,
                                 target + int(data["processing_time"]), f"x_{b}")
        model.Add(ext[b] == ent[b] + int(data["processing_time"]))

    collision_gates = 0
    for ix, b in enumerate(group):
        for c in group[ix + 1:]:
            cond = _pair_conds(cmp, ent[b], ext[b], b, ent[c], ext[c], c)
            for j, bay in enumerate(bays):
                for bi, bp in enumerate(candidates[b][j]):
                    left = Block(b, prob["blocks"][b], *bp)
                    for ci, cp in enumerate(candidates[c][j]):
                        right = Block(c, prob["blocks"][c], *cp)
                        both = [pick[b, j, bi], pick[c, j, ci]]
                        flags = _flags(bay, left, right)
                        for flag, key in zip(flags, _KEYS):
                            if flag:
                                _gate(model, both, cond[key])
                                collision_gates += 1

    # Find the smallest coherent perturbation; preferences break equal-move
    # layouts. The current slice plus the extra seed is infeasible, so at least
    # one placement must move.
    move_terms = []
    pref_terms = []
    tard_terms = []
    for b in group:
        old = assignments[b]
        old_key = (int(old["x"]), int(old["y"]), int(old["orient_idx"]))
        for j in range(len(bays)):
            pref = max(prob["blocks"][b]["bay_preferences"]) - prob["blocks"][b]["bay_preferences"][j]
            for ci, key in enumerate(candidates[b][j]):
                lit = pick[b, j, ci]
                if j != old["bay_id"] or key != old_key:
                    move_terms.append(lit)
                pref_terms.append(pref * lit)
                if j == old["bay_id"] and key == old_key:
                    model.AddHint(lit, 1)
        hinted_entry = min(target, max(int(prob["blocks"][b]["release_time"]),
                                       int(old["entry"])))
        model.AddHint(ent[b], hinted_entry)
        tard_cap = max(1, target + int(prob["blocks"][b]["processing_time"])
                       - int(prob["blocks"][b]["due_date"]))
        tard = model.NewIntVar(0, tard_cap, f"st_{b}")
        model.AddMaxEquality(tard, [ext[b] - int(prob["blocks"][b]["due_date"]), 0])
        tard_terms.append(tard)
    model.Minimize(1_000_000 * sum(tard_terms)
                   + 10_000 * sum(move_terms) + sum(pref_terms))

    build = time.monotonic() - start
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, seconds - build)
    solver.parameters.num_search_workers = int(os.environ.get("LNS_WORKERS", "8"))
    solver.parameters.random_seed = int(os.environ.get("LNS_SEED", "1"))
    status = solver.Solve(model)
    tag = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, f"{tag} build={build:.1f}s gates={collision_gates}", time.monotonic() - start
    source = {}
    moved = 0
    for b in group:
        old = assignments[b]
        for j in range(len(bays)):
            for ci, (x, y, oi) in enumerate(candidates[b][j]):
                if solver.Value(pick[b, j, ci]):
                    entry = int(solver.Value(ent[b]))
                    source[b] = {"bay_id": j, "x": x, "y": y, "orient_idx": oi,
                                 "entry": entry,
                                 "exit": entry + int(prob["blocks"][b]["processing_time"])}
                    moved += int(j != old["bay_id"] or
                                 (x, y, oi) != (int(old["x"]), int(old["y"]),
                                                int(old["orient_idx"])))
                    break
    return source, f"{tag} build={build:.1f}s gates={collision_gates} moved={moved}", time.monotonic() - start


def run_slice(prob: dict, assignments: dict, base_obj: float, budget: float,
              static_candidates: int, dynamic_candidates: int):
    blocks = prob["blocks"]
    seed = max((b for b, a in assignments.items() if a["exit"] > blocks[b]["due_date"]),
               key=lambda b: assignments[b]["exit"] - blocks[b]["due_date"])
    target, static_group, dynamic_group = _slice_group(prob, assignments, seed)
    precomputed = os.environ.get("LNS_PRECOMPUTED_SOURCE")
    static_t = 0.55 * budget
    print(f"slice seed={seed} target={target} point={len(static_group)} "
          f"span={len(dynamic_group)} "
          f"static_candidates={static_candidates}", flush=True)
    relaxed = None
    if precomputed:
        raw = json.load(open(precomputed))
        relaxed, _, _, _ = M._parse_solution(prob, raw)
        source = {b: relaxed[b] for b in dynamic_group}
        elapsed = 0.0
        print(f"  loaded source {precomputed}", flush=True)
    else:
        source, tag, elapsed = _static_repack(
            prob, assignments, static_group, target, static_candidates, static_t)
        if source is None:
            print(f"  static {tag} elapsed={elapsed:.1f}s", flush=True)
            return assignments, base_obj
        print(f"  static {tag} elapsed={elapsed:.1f}s", flush=True)
    force_ontime = seed if os.environ.get("LNS_FORCE_ONTIME", "0") == "1" else None
    force_delta = int(os.environ.get("LNS_FORCE_DELTA", "0"))
    if not precomputed and os.environ.get("LNS_RELAXED_SOURCE", "0") == "1":
        relaxed_t = max(10.0, 0.35 * (budget - elapsed))
        relaxed, rtag, relapsed = _solve(
            prob, assignments, dynamic_group, dynamic_candidates,
            relaxed_t, source=source, force_ontime=force_ontime,
            force_bid=seed, force_delta=force_delta, skip_frozen=True)
        elapsed += relapsed
        if relaxed is not None:
            source = {b: relaxed[b] for b in dynamic_group}
            print(f"  relaxed {rtag} elapsed={relapsed:.1f}s", flush=True)
            relaxed_result = check_feasibility(
                prob, {"operations": M._build_operations(relaxed)})
            print(f"  relaxed-check feasible={relaxed_result['feasible']} "
                  f"stage={relaxed_result['stage']} "
                  f"violations={len(relaxed_result['violations'])}", flush=True)
            for violation in relaxed_result["violations"][:12]:
                print(f"    {violation}", flush=True)
            relaxed_out = os.environ.get("LNS_RELAXED_OUT")
            if relaxed_out:
                with open(relaxed_out, "w") as handle:
                    json.dump({"operations": M._build_operations(relaxed)},
                              handle, sort_keys=True)
            if os.environ.get("LNS_RELAXED_ONLY", "0") == "1":
                return assignments, base_obj
        else:
            print(f"  relaxed failed {rtag} elapsed={relapsed:.1f}s", flush=True)
    if relaxed is not None and os.environ.get("LNS_EXPAND_VIOLATIONS", "0") == "1":
        relaxed_result = check_feasibility(
            prob, {"operations": M._build_operations(relaxed)})
        violation_ids = sorted({int(value) for violation in relaxed_result["violations"]
                                for value in re.findall(r"block (\d+)", violation)})
        fields = ("bay_id", "x", "y", "orient_idx", "entry", "exit")
        changed = [b for b in relaxed
                   if any(relaxed[b].get(field) != assignments[b].get(field)
                          for field in fields)]
        added = [b for b in sorted(set(violation_ids + changed))
                 if b not in dynamic_group]
        dynamic_group.extend(added)
        source = {b: relaxed[b] for b in dynamic_group}
        print(f"  closure added={added} span={len(dynamic_group)}", flush=True)
        if precomputed and os.environ.get("LNS_RESOLVE_CLOSURE", "0") == "1":
            closure_t = max(10.0, 0.35 * budget)
            resolved, ctag, celapsed = _solve(
                prob, assignments, dynamic_group, dynamic_candidates,
                closure_t, source=source, force_ontime=force_ontime,
                force_bid=seed, force_delta=force_delta, skip_frozen=True)
            elapsed += celapsed
            if resolved is None:
                print(f"  closure-resolve failed {ctag} elapsed={celapsed:.1f}s", flush=True)
            else:
                relaxed = resolved
                source = {b: relaxed[b] for b in dynamic_group}
                resolved_result = check_feasibility(
                    prob, {"operations": M._build_operations(relaxed)})
                print(f"  closure-resolve {ctag} elapsed={celapsed:.1f}s "
                      f"check-stage={resolved_result['stage']} "
                      f"violations={len(resolved_result['violations'])}", flush=True)
                for violation in resolved_result["violations"][:12]:
                    print(f"    {violation}", flush=True)
                relaxed_out = os.environ.get("LNS_RELAXED_OUT")
                if relaxed_out:
                    with open(relaxed_out, "w") as handle:
                        json.dump({"operations": M._build_operations(relaxed)},
                                  handle, sort_keys=True)
                if os.environ.get("LNS_RELAXED_ONLY", "0") == "1":
                    return assignments, base_obj
    remain = max(1.0, budget - elapsed)
    candidate, dtag, delapsed = _solve(
        prob, assignments, dynamic_group, dynamic_candidates, remain, source=source,
        force_ontime=force_ontime,
        force_bid=seed,
        force_delta=force_delta)
    if candidate is None:
        print(f"  dynamic {dtag} elapsed={delapsed:.1f}s", flush=True)
        return assignments, base_obj
    result = check_feasibility(prob, {"operations": M._build_operations(candidate)})
    if result["feasible"] and result["objective"] < base_obj - 1e-6:
        print(f"  ACCEPT dynamic {dtag} elapsed={delapsed:.1f}s obj "
              f"{base_obj:.0f}->{result['objective']:.0f} Z1->{result['obj1']:.0f}", flush=True)
        return candidate, float(result["objective"])
    why = (f"infeasible-stage-{result['stage']}" if not result["feasible"]
           else f"no-gain-{result['objective']:.0f}")
    detail = (f" Z1={result.get('obj1')} Z2={result.get('obj2')} Z3={result.get('obj3')}"
              if result["feasible"] else "")
    print(f"  reject dynamic {dtag} elapsed={delapsed:.1f}s {why}{detail}", flush=True)
    return assignments, base_obj


def run_all(prob: dict, assignments: dict, base_obj: float, budget: float,
            per_bay: int, source_path: str | None):
    source = None
    if source_path:
        raw = json.load(open(source_path))
        source, _, _, _ = M._parse_solution(prob, raw)
    movers = list(range(len(prob["blocks"])))
    force_delta = int(os.environ.get("LNS_FORCE_DELTA", "0"))
    seed = max((b for b, a in assignments.items()
                if a["exit"] > prob["blocks"][b]["due_date"]),
               key=lambda b: assignments[b]["exit"] - prob["blocks"][b]["due_date"])
    print(f"all-block model n={len(movers)} candidates={per_bay} "
          f"seed={seed} source={source_path}", flush=True)
    candidate, tag, elapsed = _solve(
        prob, assignments, movers, per_bay, budget, source=source,
        force_bid=seed, force_delta=force_delta, skip_frozen=True)
    if candidate is None:
        print(f"  all-block failed {tag} elapsed={elapsed:.1f}s", flush=True)
        return assignments, base_obj
    result = check_feasibility(prob, {"operations": M._build_operations(candidate)})
    print(f"  all-block {tag} elapsed={elapsed:.1f}s feasible={result['feasible']} "
          f"obj={result.get('objective')} Z1={result.get('obj1')}", flush=True)
    if result["feasible"] and result["objective"] < base_obj - 1e-6:
        return candidate, float(result["objective"])
    return assignments, base_obj


def run(prob: dict, assignments: dict, base_obj: float, budget: float,
        window: int, per_bay: int, attempts: int):
    deadline = time.monotonic() + budget
    best_obj = base_obj
    tried = set()
    for turn in range(attempts):
        tardy = sorted((b for b, a in assignments.items()
                        if a["exit"] > prob["blocks"][b]["due_date"] and b not in tried),
                       key=lambda b: assignments[b]["exit"] - prob["blocks"][b]["due_date"],
                       reverse=True)
        if not tardy or deadline - time.monotonic() < 2.0:
            break
        seed = tardy[0]
        tried.add(seed)
        movers, blockers = _causal_neighborhood(
            prob, assignments, seed, window, per_bay)
        slice_t = min(deadline - time.monotonic(), max(5.0, budget / attempts))
        before_z1 = sum(max(0, a["exit"] - prob["blocks"][b]["due_date"])
                        for b, a in assignments.items())
        print(f"turn={turn + 1} seed={seed} tard={assignments[seed]['exit'] - prob['blocks'][seed]['due_date']} "
              f"movers={len(movers)} blockers={blockers} slice={slice_t:.1f}s", flush=True)
        candidate, tag, elapsed = _solve(prob, assignments, movers, per_bay, slice_t)
        if candidate is None:
            print(f"  {tag} elapsed={elapsed:.1f}s no solution", flush=True)
            continue
        result = check_feasibility(prob, {"operations": M._build_operations(candidate)})
        if result["feasible"] and result["objective"] < best_obj - 1e-6:
            after_z1 = result["obj1"]
            print(f"  ACCEPT {tag} elapsed={elapsed:.1f}s obj {best_obj:.0f}->{result['objective']:.0f} "
                  f"Z1 {before_z1:.0f}->{after_z1:.0f}", flush=True)
            assignments = candidate
            best_obj = float(result["objective"])
            tried.clear()
        else:
            why = (f"infeasible-stage-{result['stage']}" if not result["feasible"]
                   else f"no-gain-{result['objective']:.0f}")
            print(f"  reject {tag} elapsed={elapsed:.1f}s {why}", flush=True)
    return assignments, best_obj


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("instance")
    parser.add_argument("solution")
    parser.add_argument("seconds", nargs="?", type=float, default=180.0)
    parser.add_argument("window", nargs="?", type=int, default=20)
    parser.add_argument("candidates", nargs="?", type=int, default=6)
    parser.add_argument("--attempts", type=int, default=4)
    parser.add_argument("--slice", action="store_true")
    parser.add_argument("--all-blocks", action="store_true")
    parser.add_argument("--dynamic-candidates", type=int, default=3)
    parser.add_argument("--out")
    args = parser.parse_args()

    prob = json.load(open(args.instance))
    assignments, base_obj = _load_assignments(prob, args.solution)
    initial = check_feasibility(prob, {"operations": M._build_operations(assignments)})
    print(f"base obj={base_obj:.0f} Z1={initial['obj1']:.0f} window={args.window} "
          f"candidates={args.candidates}", flush=True)
    if args.all_blocks:
        assignments, best_obj = run_all(
            prob, assignments, base_obj, args.seconds,
            args.dynamic_candidates, os.environ.get("LNS_PRECOMPUTED_SOURCE"))
    elif args.slice:
        assignments, best_obj = run_slice(
            prob, assignments, base_obj, args.seconds,
            args.candidates, args.dynamic_candidates)
    else:
        assignments, best_obj = run(prob, assignments, base_obj, args.seconds,
                                    args.window, args.candidates, args.attempts)
    solution = {"operations": M._build_operations(assignments)}
    final = check_feasibility(prob, solution)
    print(f"FINAL feasible={final['feasible']} obj={best_obj:.0f} Z1={final.get('obj1')} "
          f"delta={best_obj - base_obj:+.0f}", flush=True)
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(solution, handle, sort_keys=True)


if __name__ == "__main__":
    main()
