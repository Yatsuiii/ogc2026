"""From-empty global crane-safe lane scheduler.

Usage: lane_master.py SUB_DIR INSTANCE BUDGET OUTPUT

Every block rests against the lower y boundary.  Co-present blocks are separated
along x, so their full bounding boxes never overlap and crane entry/exit is safe.
CP-SAT jointly chooses bay, orientation, x position, and entry time globally.
"""
from __future__ import annotations

import json
import math
import os
import sys

if len(sys.argv) != 5:
    raise SystemExit(__doc__)

SUB_DIR, INSTANCE_PATH, BUDGET_S, OUTPUT_PATH = sys.argv[1:]
sys.path.insert(0, os.path.abspath(SUB_DIR))

import baseline_greedy as bg  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import check_feasibility  # noqa: E402

SCALE = 10_000
WORKERS = int(os.environ.get("LANE_WORKERS", "4"))


def _options(prob: dict, bid: int) -> list[dict]:
    result = []
    block = prob["blocks"][bid]
    for bay_id, bay in enumerate(prob["bays"]):
        for orient in range(len(block["shape"])):
            x0, y0, x1, y1 = bg._block_bbox(block, orient)
            xmin = math.ceil(-x0)
            xmax = math.floor(bay["width"] - x1)
            y = math.ceil(-y0)
            if xmin > xmax or y + y1 > bay["height"] + 1e-9:
                continue
            left_offset = math.floor(SCALE * x0)
            width = math.ceil(SCALE * x1) - left_offset
            result.append({
                "bay": bay_id,
                "orient": orient,
                "xmin": xmin,
                "xmax": xmax,
                "y": y,
                "left_offset": left_offset,
                "width": width,
            })
    return result


def _load_objective(model, prob, choices, selected):
    blocks = prob["blocks"]
    total = sum(int(block["workload"]) for block in blocks)
    loads = []
    for bay_id in range(len(prob["bays"])):
        load = model.NewIntVar(0, total, f"load_{bay_id}")
        terms = [
            int(blocks[bid]["workload"]) * selected[bid, oi]
            for bid in range(len(blocks))
            for oi, option in enumerate(choices[bid])
            if option["bay"] == bay_id
        ]
        model.Add(load == sum(terms))
        loads.append(load)

    areas = [bay["width"] * bay["height"] for bay in prob["bays"]]
    average = sum(areas) / len(areas)
    factors = [round(1000 * average / area) for area in areas]
    scaled = model.NewIntVar(0, total * max(factors), "z2_scaled")
    for left in range(len(loads)):
        for right in range(left + 1, len(loads)):
            delta = factors[left] * loads[left] - factors[right] * loads[right]
            model.Add(scaled >= delta)
            model.Add(scaled >= -delta)
    z2 = model.NewIntVar(0, total * 2, "z2")
    model.AddDivisionEquality(z2, scaled, 1000)
    return z2


def solve(prob: dict, budget: float) -> tuple[dict | None, str]:
    blocks = prob["blocks"]
    choices = {bid: _options(prob, bid) for bid in range(len(blocks))}
    if any(not options for options in choices.values()):
        return None, "a block fits no lane"

    max_due = max(int(block["due_date"]) for block in blocks)
    total_proc = sum(int(block["processing_time"]) for block in blocks)
    horizon = max_due + total_proc + 5
    model = cp_model.CpModel()
    entry, exit_t, tardy, selected, xpos = {}, {}, {}, {}, {}
    x_intervals = [[] for _ in prob["bays"]]
    t_intervals = [[] for _ in prob["bays"]]

    serial_clock = 0
    for bid, block in enumerate(blocks):
        release = int(block["release_time"])
        proc = int(block["processing_time"])
        due = int(block["due_date"])
        entry[bid] = model.NewIntVar(release, horizon - proc, f"entry_{bid}")
        exit_t[bid] = model.NewIntVar(release + proc, horizon, f"exit_{bid}")
        model.Add(exit_t[bid] == entry[bid] + proc)
        tardy[bid] = model.NewIntVar(0, horizon, f"tardy_{bid}")
        model.AddMaxEquality(tardy[bid], [exit_t[bid] - due, 0])

        serial_clock = max(serial_clock, release)
        model.AddHint(entry[bid], serial_clock)
        model.AddHint(exit_t[bid], serial_clock + proc)
        model.AddHint(tardy[bid], max(0, serial_clock + proc - due))

        option_bools = []
        for oi, option in enumerate(choices[bid]):
            present = model.NewBoolVar(f"choose_{bid}_{oi}")
            selected[bid, oi] = present
            option_bools.append(present)
            model.AddHint(present, int(oi == 0))
            x = model.NewIntVar(option["xmin"], option["xmax"], f"x_{bid}_{oi}")
            xpos[bid, oi] = x
            model.AddHint(x, option["xmin"])
            left = model.NewIntVar(
                SCALE * option["xmin"] + option["left_offset"],
                SCALE * option["xmax"] + option["left_offset"],
                f"left_{bid}_{oi}",
            )
            model.Add(left == SCALE * x + option["left_offset"])
            x_interval = model.NewOptionalFixedSizeIntervalVar(
                left, option["width"], present, f"xi_{bid}_{oi}"
            )
            t_interval = model.NewOptionalFixedSizeIntervalVar(
                entry[bid], proc, present, f"ti_{bid}_{oi}"
            )
            x_intervals[option["bay"]].append(x_interval)
            t_intervals[option["bay"]].append(t_interval)
        model.AddExactlyOne(option_bools)

        # Guaranteed-feasible serial incumbent.
        serial_clock += proc + 1

    for bay_id in range(len(prob["bays"])):
        model.AddNoOverlap2D(x_intervals[bay_id], t_intervals[bay_id])

    z2 = _load_objective(model, prob, choices, selected)
    pref_terms = []
    for bid, block in enumerate(blocks):
        prefs = block["bay_preferences"]
        best = max(prefs)
        pref_terms.extend(
            int(best - prefs[option["bay"]]) * selected[bid, oi]
            for oi, option in enumerate(choices[bid])
        )
    weights = prob["weights"]
    primary = (
        int(weights["w1"]) * sum(tardy.values())
        + int(weights["w2"]) * z2
        + int(weights["w3"]) * sum(pref_terms)
    )
    model.Minimize(primary * 1000 + sum(entry.values()))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = budget
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719
    solver.parameters.search_branching = cp_model.HINT_SEARCH
    solver.parameters.repair_hint = True
    solver.parameters.hint_conflict_limit = 100_000
    solver.parameters.log_search_progress = os.environ.get("LANE_LOG", "0") == "1"
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, solver.StatusName(status)

    assignments = {}
    for bid in range(len(blocks)):
        for oi, option in enumerate(choices[bid]):
            if solver.Value(selected[bid, oi]):
                assignments[bid] = {
                    "block_id": bid,
                    "bay_id": option["bay"],
                    "x": solver.Value(xpos[bid, oi]),
                    "y": option["y"],
                    "orient_idx": option["orient"],
                    "entry": solver.Value(entry[bid]),
                    "exit": solver.Value(exit_t[bid]),
                }
                break
    return {"operations": core._build_operations(assignments)}, solver.StatusName(status)


def main() -> None:
    with open(INSTANCE_PATH, encoding="utf-8") as handle:
        prob = json.load(handle)
    solution, status = solve(prob, float(BUDGET_S))
    if solution is None:
        print(f"FINAL status={status} no_solution")
        return
    checked = check_feasibility(prob, solution)
    print(f"FINAL status={status} feasible={checked['feasible']} stage={checked['stage']} "
          f"obj={checked.get('objective')} Z1={checked.get('obj1')} "
          f"Z2={checked.get('obj2')} Z3={checked.get('obj3')}")
    if checked["feasible"]:
        with open(OUTPUT_PATH, "w", encoding="utf-8") as handle:
            json.dump(solution, handle, separators=(",", ":"))
    elif checked.get("violations"):
        print(*checked["violations"][:10], sep="\n")


if __name__ == "__main__":
    main()
