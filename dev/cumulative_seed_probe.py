"""Time-indexed cumulative constructor feeding the exact v81 realizer/engine.

CP-SAT jointly chooses bay and start order using a calibrated footprint-capacity
relaxation. The selected plan is then rebuilt with v81's exact geometry and is
accepted only after the organizer checker confirms a strict improvement.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.environ.get("SUB", os.path.join(ROOT, "archive/submissions/submission_v81"))
if SUB not in sys.path:
    sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402

AREA_SCALE = 100
LOAD_SCALE = 10_000


def _footprint_area(block: dict) -> float:
    points = block["shape"][0]["layers"][-1]
    return abs(sum(
        points[i][0] * points[(i + 1) % len(points)][1]
        - points[(i + 1) % len(points)][0] * points[i][1]
        for i in range(len(points))
    ) / 2.0)


def _fits(block: dict, bay: Bay) -> bool:
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = M.bg._block_bbox(block, oi)
        if x1 - x0 <= bay.width + 1e-6 and y1 - y0 <= bay.height + 1e-6:
            return True
    return False


def _capacities(prob: dict, incumbent: dict, alpha: float) -> list[int]:
    demands = [max(1, round(_footprint_area(block) * AREA_SCALE))
               for block in prob["blocks"]]
    max_exit = max(int(a["exit"]) for a in incumbent.values())
    capacities = []
    for j, bay in enumerate(prob["bays"]):
        incumbent_peak = max(
            sum(demands[b] for b, a in incumbent.items()
                if a["bay_id"] == j and a["entry"] <= t < a["exit"])
            for t in range(max_exit + 1)
        )
        area_cap = round(alpha * bay["width"] * bay["height"] * AREA_SCALE)
        capacities.append(max(incumbent_peak, area_cap))
    return capacities


def _solve_plan(prob: dict, incumbent: dict, seconds: float, alpha: float,
                max_moves: int):
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    n, nb = len(blocks), len(bays)
    horizon = max(
        max(int(a["exit"]) for a in incumbent.values()),
        max(int(b["due_date"]) for b in blocks),
    ) + max(int(b["processing_time"]) for b in blocks) + 5
    capacities = _capacities(prob, incumbent, alpha)
    demands = [max(1, round(_footprint_area(block) * AREA_SCALE))
               for block in blocks]

    model = cp_model.CpModel()
    start, end, pick = {}, {}, {}
    intervals = [[] for _ in bays]
    interval_demands = [[] for _ in bays]
    for b, block in enumerate(blocks):
        release = int(block["release_time"])
        proc = int(block["processing_time"])
        start[b] = model.NewIntVar(release, horizon - proc, f"s{b}")
        end[b] = model.NewIntVar(release + proc, horizon, f"e{b}")
        model.Add(end[b] == start[b] + proc)
        choices = []
        for j, bay in enumerate(bays):
            if not _fits(block, bay) or demands[b] > capacities[j]:
                continue
            lit = model.NewBoolVar(f"x{b}_{j}")
            pick[b, j] = lit
            choices.append(lit)
            intervals[j].append(model.NewOptionalIntervalVar(
                start[b], proc, end[b], lit, f"i{b}_{j}"))
            interval_demands[j].append(demands[b])
        if not choices:
            return None, "no-fitting-bay"
        model.AddExactlyOne(choices)
    for j in range(nb):
        model.AddCumulative(intervals[j], interval_demands[j], capacities[j])
    if max_moves > 0:
        moved = [lit for (b, j), lit in pick.items()
                 if j != incumbent[b]["bay_id"]]
        model.Add(sum(moved) <= max_moves)

    tard = []
    for b, block in enumerate(blocks):
        value = model.NewIntVar(0, horizon, f"t{b}")
        model.AddMaxEquality(value, [end[b] - int(block["due_date"]), 0])
        tard.append(value)

    factors = M._bay_weights(prob["bays"])
    max_work = sum(int(block["workload"]) for block in blocks)
    loads = []
    for j in range(nb):
        load = model.NewIntVar(0, round(max(factors) * max_work * LOAD_SCALE) + 1,
                               f"l{j}")
        model.Add(load == sum(
            round(factors[j] * blocks[b]["workload"] * LOAD_SCALE) * lit
            for (b, jj), lit in pick.items() if jj == j
        ))
        loads.append(load)
    z2_scaled = model.NewIntVar(0, round(max(factors) * max_work * LOAD_SCALE) + 1,
                                "z2s")
    for j in range(nb):
        for k in range(nb):
            if j != k:
                model.Add(z2_scaled >= loads[j] - loads[k])
    z2 = model.NewIntVar(0, round(max(factors) * max_work) + 1, "z2")
    model.AddDivisionEquality(z2, z2_scaled, LOAD_SCALE)

    preference = sum(
        (max(blocks[b]["bay_preferences"])
         - blocks[b]["bay_preferences"][j]) * lit
        for (b, j), lit in pick.items()
    )
    weights = prob["weights"]
    objective = (int(weights["w1"]) * sum(tard)
                 + int(weights["w2"]) * z2
                 + int(weights["w3"]) * preference)
    model.Minimize(objective)
    for b, old in incumbent.items():
        model.AddHint(start[b], int(old["entry"]))
        if (b, old["bay_id"]) in pick:
            model.AddHint(pick[b, old["bay_id"]], 1)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = 8
    solver.parameters.random_seed = int(os.environ.get("CUM_SEED", "1"))
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, solver.StatusName(status)
    plan = {
        b: (next(j for j in range(nb)
                 if (b, j) in pick and solver.Value(pick[b, j])),
            int(solver.Value(start[b])))
        for b in range(n)
    }
    tag = (f"{solver.StatusName(status)} obj={solver.ObjectiveValue():.0f} "
           f"bound={solver.BestObjectiveBound():.0f} caps={capacities}")
    return plan, tag


def _realize(prob: dict, plan: dict, deadline: float, respect_start: bool):
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    nb = len(bays)
    bay_placed: list[list[Block]] = [[] for _ in bays]
    bay_schedule: list[list[tuple[int, int]]] = [[] for _ in bays]
    bay_loads = [0.0] * nb
    assignments = {}
    bay_weights = M._bay_weights(prob["bays"])
    weights = prob["weights"]
    honored = 0
    order = sorted(range(len(blocks)),
                   key=lambda b: (plan[b][1], blocks[b]["due_date"], b))
    for b in order:
        if time.monotonic() >= deadline:
            return None, honored
        target = plan[b][0]
        original_release = blocks[b]["release_time"]
        if respect_start:
            blocks[b]["release_time"] = max(original_release, plan[b][1])
        try:
            candidate = M._try_place_block(
                b, prob, bays, bay_placed, bay_schedule, bay_loads, bay_weights,
                weights["w1"], weights["w2"], weights["w3"], restrict_bay=target)
            if (candidate is None
                    or not M._incr_feasible_insert(
                        prob, bays, assignments, b, candidate)):
                candidate = M._try_place_block(
                    b, prob, bays, bay_placed, bay_schedule, bay_loads,
                    bay_weights, weights["w1"], weights["w2"], weights["w3"])
            if (candidate is None
                    or not M._incr_feasible_insert(
                        prob, bays, assignments, b, candidate)):
                candidate = M._force_place_assign(b, prob, bays, bay_schedule)
        finally:
            blocks[b]["release_time"] = original_release
        honored += int(candidate["bay_id"] == target)
        M._insert_block(candidate, bay_placed, bay_schedule, bay_loads,
                        blocks, assignments)
    return (assignments, bay_placed, bay_schedule, bay_loads), honored


def _apply_hints_safe(prob: dict, plan: dict, state, deadline: float) -> int:
    assignments, bay_placed, bay_schedule, bay_loads = state
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    weights = prob["weights"]
    to_move = sorted(
        (b for b, (j, _start) in plan.items()
         if assignments[b]["bay_id"] != j),
        key=lambda b: (plan[b][1], blocks[b]["due_date"], b),
    )
    accepted = 0
    for b in to_move:
        if time.monotonic() >= deadline:
            break
        snapshot = M._snapshot_state(
            assignments, bay_placed, bay_schedule, bay_loads)
        M._remove_block(
            b, assignments, bay_placed, bay_schedule, bay_loads, blocks)
        target = plan[b][0]
        candidate = M._try_place_block(
            b, prob, bays, bay_placed, bay_schedule, bay_loads, bay_weights,
            weights["w1"], weights["w2"], weights["w3"], restrict_bay=target)
        if (candidate is None
                or not M._incr_feasible_insert(prob, bays, assignments, b, candidate)):
            M._restore_state(
                snapshot, assignments, bay_placed, bay_schedule, bay_loads)
            continue
        M._insert_block(
            candidate, bay_placed, bay_schedule, bay_loads, blocks, assignments)
        result = check_feasibility(
            prob, {"operations": M._build_operations(assignments)})
        if not result["feasible"]:
            M._restore_state(
                snapshot, assignments, bay_placed, bay_schedule, bay_loads)
            continue
        accepted += 1
    return accepted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("instance")
    parser.add_argument("incumbent")
    parser.add_argument("seconds", nargs="?", type=float, default=300.0)
    parser.add_argument("--plan-seconds", type=float, default=30.0)
    parser.add_argument("--alpha", type=float, default=0.50)
    parser.add_argument("--max-moves", type=int, default=0)
    parser.add_argument("--apply-hints", action="store_true")
    parser.add_argument("--respect-plan-start", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()

    prob = json.load(open(args.instance))
    incumbent, _, _, _ = M._parse_solution(prob, json.load(open(args.incumbent)))
    incumbent_solution = {"operations": M._build_operations(incumbent)}
    incumbent_result = check_feasibility(prob, incumbent_solution)
    started = time.monotonic()
    plan, tag = _solve_plan(
        prob, incumbent, args.plan_seconds, args.alpha, args.max_moves)
    print(f"plan {tag} elapsed={time.monotonic() - started:.1f}s", flush=True)
    if plan is None:
        return
    moved = sum(plan[b][0] != incumbent[b]["bay_id"] for b in plan)
    order_shift = sum(plan[b][1] != incumbent[b]["entry"] for b in plan)
    print(f"plan moved_bays={moved} shifted_starts={order_shift}", flush=True)

    hard_deadline = started + args.seconds
    if args.apply_hints:
        state = M._parse_solution(prob, incumbent_solution)
        honored = _apply_hints_safe(
            prob, plan, state,
            min(hard_deadline, time.monotonic() + 45.0))
    else:
        state, honored = _realize(
            prob, plan, min(hard_deadline, time.monotonic() + 45.0),
            args.respect_plan_start)
    if state is None:
        print("realize timed out", flush=True)
        return
    assignments, bay_placed, bay_schedule, bay_loads = state
    realized_solution = {"operations": M._build_operations(assignments)}
    realized_result = check_feasibility(prob, realized_solution)
    print(
        f"realized honored={honored}/{len(plan)} feasible={realized_result['feasible']} "
        f"obj={realized_result.get('objective')} Z1={realized_result.get('obj1')}",
        flush=True,
    )

    best_solution, best_result = incumbent_solution, incumbent_result
    if realized_result["feasible"] and realized_result["objective"] < best_result["objective"]:
        best_solution, best_result = realized_solution, realized_result
    if realized_result["feasible"] and time.monotonic() < hard_deadline - 2.0:
        bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
        weights = prob["weights"]
        settled, _ = M._reinsertion_engine(
            prob, bays, prob["blocks"], M._bay_weights(prob["bays"]),
            weights["w1"], weights["w2"], weights["w3"], assignments,
            bay_placed, bay_schedule, bay_loads, realized_result["objective"],
            hard_deadline)
        settled_result = check_feasibility(prob, settled)
        print(
            f"settled feasible={settled_result['feasible']} "
            f"obj={settled_result.get('objective')} Z1={settled_result.get('obj1')} "
            f"elapsed={time.monotonic() - started:.1f}s",
            flush=True,
        )
        if (settled_result["feasible"]
                and settled_result["objective"] < best_result["objective"]):
            best_solution, best_result = settled, settled_result
    print(
        f"FINAL {incumbent_result['objective']:.0f}->{best_result['objective']:.0f} "
        f"delta={best_result['objective'] - incumbent_result['objective']:+.0f}",
        flush=True,
    )
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(best_solution, handle, sort_keys=True)


if __name__ == "__main__":
    main()
