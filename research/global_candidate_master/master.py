"""Global discrete 2D placement and scheduling master, seeded from empty.

Usage: master.py SUB_DIR INSTANCE SEED_SOLUTION BUDGET OUTPUT

The seed must be produced from the instance alone.  Its exact placements and times are
included and hinted, guaranteeing a complete feasible incumbent.  CP-SAT then jointly
changes bay, orientation, position, and timing for every block under exact Stage-5 pair
constraints.  This differs from rolling/window repair: no placement is frozen.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time


if len(sys.argv) != 6:
    raise SystemExit(__doc__)

SUB_DIR, INSTANCE_PATH, SEED_PATH, BUDGET_S, OUTPUT_PATH = sys.argv[1:]
sys.path.insert(0, os.path.abspath(SUB_DIR))

import baseline_greedy as bg  # noqa: E402
import cpsat_repair as cr  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


CAND = max(2, int(os.environ.get("GCM_CAND", "8")))
WORKERS = max(1, int(os.environ.get("GCM_WORKERS", "4")))
LOG = os.environ.get("GCM_LOG", "0") == "1"
LNS_ONLY = os.environ.get("GCM_LNS", "0") == "1"
ANCHORS_ALL = os.environ.get("GCM_ANCHORS_ALL", "0") == "1"
MOVE_BUCKETS = max(1, int(os.environ.get("GCM_MOVE_BUCKETS", "1")))
MOVE_BUCKET = int(os.environ.get("GCM_MOVE_BUCKET", "0")) % MOVE_BUCKETS
MOVE_IDS = {
    int(value) for value in os.environ.get("GCM_MOVE_IDS", "").split(",") if value
}


def _static_positions(bay: Bay, bbox: tuple) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = bbox
    xmin, ymin = math.ceil(-x0), math.ceil(-y0)
    xmax, ymax = math.floor(bay.width - x1), math.floor(bay.height - y1)
    if xmin > xmax or ymin > ymax:
        return []
    xs = sorted({xmin, xmax, (xmin + xmax) // 2})
    ys = sorted({ymin, ymax, (ymin + ymax) // 2})
    return [(x, y) for y in ys for x in xs]


def _candidate_sets(prob: dict, bays: list[Bay], seed: dict[int, dict]) -> dict:
    blocks = prob["blocks"]
    seed_loads = [0.0] * len(bays)
    for bid, assignment in seed.items():
        seed_loads[assignment["bay_id"]] += blocks[bid]["workload"]
    bay_weights = core._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][key] for key in ("w1", "w2", "w3"))

    result = {}
    for bid, block in enumerate(blocks):
        incumbent = seed[bid]
        keep = (incumbent["bay_id"], incumbent["x"], incumbent["y"],
                incumbent["orient_idx"])
        movable = (bid in MOVE_IDS if MOVE_IDS else
                   ((bid * 104729 + 17) % MOVE_BUCKETS) == MOVE_BUCKET)
        if not movable:
            result[bid] = [keep]
            continue
        release = int(block["release_time"])
        proc = int(block["processing_time"])
        due = int(block["due_date"])
        current_bay = incumbent["bay_id"]
        by_bay: list[list[tuple[bool, float, tuple[int, int, int, int]]]] = [
            [] for _ in bays
        ]
        seen = {keep}
        prefs = block["bay_preferences"]
        for bay_id, bay in enumerate(bays):
            active_ids = [
                other for other, assignment in seed.items()
                if other != bid and assignment["bay_id"] == bay_id
                and assignment["exit"] > release
            ]
            anchor_ids = ([
                other for other, assignment in seed.items()
                if other != bid and assignment["bay_id"] == bay_id
            ] if ANCHORS_ALL else active_ids)
            active = [
                cr._blk(blocks, other, seed[other]["x"], seed[other]["y"],
                        seed[other]["orient_idx"])
                for other in active_ids
            ]
            schedules = [
                (seed[other]["entry"], seed[other]["exit"])
                for other in active_ids
            ]
            anchors = [
                cr._blk(blocks, other, seed[other]["x"], seed[other]["y"],
                        seed[other]["orient_idx"])
                for other in anchor_ids
            ]
            anchor_boxes = [placed.bounding_rect() for placed in anchors]
            for orient in range(len(block["shape"])):
                bbox = bg._block_bbox(block, orient)
                points = core._gen_candidates(bay, anchors, anchor_boxes, bbox)
                points.extend(_static_positions(bay, bbox))
                for x, y in points:
                    key = (bay_id, int(x), int(y), orient)
                    if key in seen:
                        continue
                    placed = cr._blk(blocks, bid, x, y, orient)
                    if not bay.contains_block(placed):
                        continue
                    seen.add(key)
                    entry, exit_t = bg._find_earliest_slot(
                        placed, bay, active, schedules, release, proc
                    )
                    loads = seed_loads.copy()
                    loads[current_bay] -= block["workload"]
                    loads[bay_id] += block["workload"]
                    weighted = [load * weight for load, weight in
                                zip(loads, bay_weights)]
                    z2 = math.floor(max(weighted) - min(weighted))
                    tardy = 0 if exit_t is None else max(0, exit_t - due)
                    score = (w1 * tardy + w2 * z2
                             + w3 * (max(prefs) - prefs[bay_id]))
                    by_bay[bay_id].append((entry is None, score, key))
        for row in by_bay:
            row.sort(key=lambda item: (item[0], item[1]))

        options = [keep]
        cursor = [0] * len(bays)
        while len(options) < CAND:
            advanced = False
            for bay_id, row in enumerate(by_bay):
                if cursor[bay_id] < len(row):
                    options.append(row[cursor[bay_id]][2])
                    cursor[bay_id] += 1
                    advanced = True
                    if len(options) >= CAND:
                        break
            if not advanced:
                break
        # Rotating placement neighborhoods keep every block's timing globally free,
        # while only one deterministic bucket receives the widened spatial columns in
        # this round.  This avoids the quadratic conflict explosion of widening every
        # block at once; successive rounds rotate through the complete instance.
        result[bid] = options
    return result


def _geo_flags(bay: Bay, left, right) -> tuple[bool, bool, bool, bool, bool]:
    """Native geometry equivalent of cpsat_repair._geo_flags."""
    return (
        bool(core._fast_collisions(bay, [left, right])),
        bool(core._fast_entry(bay, [right], left, fast=True)),
        bool(core._fast_entry(bay, [left], right, fast=True)),
        bool(core._fast_exit(bay, [right], left, fast=True)),
        bool(core._fast_exit(bay, [left], right, fast=True)),
    )


def _variables(model, prob: dict, candidates: dict, horizon: int):
    pick, entry, exit_t = {}, {}, {}
    for bid, block in enumerate(prob["blocks"]):
        release, proc = int(block["release_time"]), int(block["processing_time"])
        entry[bid] = model.NewIntVar(release, horizon - proc, f"e_{bid}")
        exit_t[bid] = model.NewIntVar(release + proc, horizon, f"x_{bid}")
        model.Add(exit_t[bid] == entry[bid] + proc)
        lits = []
        for ci in range(len(candidates[bid])):
            pick[bid, ci] = model.NewBoolVar(f"p_{bid}_{ci}")
            lits.append(pick[bid, ci])
        model.AddExactlyOne(lits)
    return pick, entry, exit_t


def _geometry(model, prob, bays, candidates, pick, entry, exit_t):
    cmp = cr._Cmp(model)
    blocks = prob["blocks"]
    conflict_rows = flags_found = 0
    for left in range(len(blocks)):
        for right in range(left + 1, len(blocks)):
            active = []
            for li, (bay_id, x1, y1, o1) in enumerate(candidates[left]):
                first = cr._blk(blocks, left, x1, y1, o1)
                for ri, (other_bay, x2, y2, o2) in enumerate(candidates[right]):
                    if bay_id != other_bay:
                        continue
                    flags = _geo_flags(
                        bays[bay_id], first,
                        cr._blk(blocks, right, x2, y2, o2),
                    )
                    if any(flags):
                        active.append((li, ri, flags))
            if not active:
                continue
            conflict_rows += len(active)
            cond = cr._pair_conds(
                cmp, entry[left], exit_t[left], left,
                entry[right], exit_t[right], right,
            )
            for li, ri, flags in active:
                for flag, key in zip(flags, cr._KEYS):
                    if flag:
                        flags_found += 1
                        cr._gate(model, [pick[left, li], pick[right, ri]], cond[key])
    return conflict_rows, flags_found


def _objective(model, prob, candidates, pick, exit_t, horizon):
    blocks, bays = prob["blocks"], prob["bays"]
    tardy = []
    for bid, block in enumerate(blocks):
        value = model.NewIntVar(0, horizon, f"t_{bid}")
        model.AddMaxEquality(value, [exit_t[bid] - int(block["due_date"]), 0])
        tardy.append(value)

    total = sum(int(block["workload"]) for block in blocks)
    loads = []
    for bay_id in range(len(bays)):
        load = model.NewIntVar(0, total, f"load_{bay_id}")
        model.Add(load == sum(
            int(blocks[bid]["workload"]) * pick[bid, ci]
            for bid in range(len(blocks))
            for ci, option in enumerate(candidates[bid])
            if option[0] == bay_id
        ))
        loads.append(load)
    areas = [int(bay["width"] * bay["height"]) for bay in bays]
    # u_j = average_area / area_j.  Use one exact common denominator so the
    # master's floor(max(abs(u_j*load_j-u_k*load_k))) matches Stage 5 exactly.
    area_lcm = math.lcm(*areas)
    denominator = len(areas) * area_lcm
    factors = [sum(areas) * area_lcm // area for area in areas]
    z2_scaled = model.NewIntVar(0, total * max(factors), "z2_scaled")
    for left in range(len(bays)):
        for right in range(left + 1, len(bays)):
            delta = factors[left] * loads[left] - factors[right] * loads[right]
            model.Add(z2_scaled >= delta)
            model.Add(z2_scaled >= -delta)
    z2 = model.NewIntVar(0, total * 2, "z2")
    model.AddDivisionEquality(z2, z2_scaled, denominator)

    pref = []
    for bid, block in enumerate(blocks):
        best = max(block["bay_preferences"])
        pref.extend(
            int(best - block["bay_preferences"][option[0]]) * pick[bid, ci]
            for ci, option in enumerate(candidates[bid])
        )
    weights = prob["weights"]
    value = (
        int(weights["w1"]) * sum(tardy)
        + int(weights["w2"]) * z2
        + int(weights["w3"]) * sum(pref)
    )
    model.Minimize(value)
    return value


def main() -> None:
    prob = json.load(open(INSTANCE_PATH, encoding="utf-8"))
    seed_sol = json.load(open(SEED_PATH, encoding="utf-8"))
    seed_rc = check_feasibility(prob, seed_sol)
    if not seed_rc["feasible"]:
        raise RuntimeError(f"seed infeasible: {seed_rc}")
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    seed, _placed, _schedules, _loads = core._parse_solution(prob, seed_sol)
    candidates = _candidate_sets(prob, bays, seed)
    horizon = max(max(a["exit"] for a in seed.values()),
                  max(int(block["due_date"]) for block in prob["blocks"]))
    horizon += sum(int(block["processing_time"]) for block in prob["blocks"])

    started = time.monotonic()
    model = cp_model.CpModel()
    pick, entry, exit_t = _variables(model, prob, candidates, horizon)
    rows, flags = _geometry(model, prob, bays, candidates, pick, entry, exit_t)
    objective = _objective(model, prob, candidates, pick, exit_t, horizon)
    # A complete hint is not a CP-SAT incumbent. Under a short cutoff the solver may
    # otherwise return a feasible state worse than the seed before it reconstructs the
    # hinted solution. The checker objective is integral and this model matches it, so
    # this hard bound makes every neighborhood monotone by construction.
    model.Add(objective <= int(math.floor(seed_rc["objective"])))
    for bid, assignment in seed.items():
        model.AddHint(entry[bid], int(assignment["entry"]))
        model.AddHint(exit_t[bid], int(assignment["exit"]))
        for ci, option in enumerate(candidates[bid]):
            chosen = option == (
                assignment["bay_id"], assignment["x"], assignment["y"],
                assignment["orient_idx"],
            )
            model.AddHint(pick[bid, ci], int(chosen))
    build = time.monotonic() - started
    print(f"GCM {prob.get('name')} n={len(prob['blocks'])} "
          f"choices={sum(map(len, candidates.values()))} rows={rows} flags={flags} "
          f"seed={seed_rc['objective']:,.0f} build={build:.1f}s", flush=True)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.5, float(BUDGET_S) - build)
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719
    solver.parameters.search_branching = cp_model.HINT_SEARCH
    solver.parameters.repair_hint = True
    solver.parameters.hint_conflict_limit = 1_000_000
    if LNS_ONLY:
        # The seed is a complete checker-feasible incumbent.  On the dense masters the
        # global lower bound is intentionally weak, so proof search spends most of its
        # budget away from incumbent improvement.  LNS-only keeps the same exact model
        # and candidate universe but dedicates workers to neighborhoods of that seed.
        solver.parameters.use_lns_only = True
        solver.parameters.diversify_lns_params = True
    solver.parameters.log_search_progress = LOG
    status = solver.Solve(model)
    print(f"status={solver.StatusName(status)} bound={solver.BestObjectiveBound():,.0f} "
          f"wall={time.monotonic() - started:.1f}s", flush=True)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return
    assignments = {}
    for bid in range(len(prob["blocks"])):
        for ci, (bay_id, x, y, orient) in enumerate(candidates[bid]):
            if solver.Value(pick[bid, ci]):
                assignments[bid] = {
                    "block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                    "orient_idx": orient, "entry": solver.Value(entry[bid]),
                    "exit": solver.Value(exit_t[bid]),
                }
                break
    solution = {"operations": core._build_operations(assignments)}
    checked = check_feasibility(prob, solution)
    print(f"FINAL model={solver.Value(objective):,.0f} feasible={checked['feasible']} "
          f"stage={checked['stage']} obj={checked.get('objective')} "
          f"Z1={checked.get('obj1')} Z2={checked.get('obj2')} "
          f"Z3={checked.get('obj3')}", flush=True)
    if checked["feasible"] and checked["objective"] <= seed_rc["objective"]:
        with open(OUTPUT_PATH, "w", encoding="utf-8") as handle:
            json.dump(solution, handle, separators=(",", ":"))


if __name__ == "__main__":
    main()
