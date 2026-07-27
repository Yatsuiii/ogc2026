"""Conservative whole-instance space-time box model.

Blocks jointly choose bay, integer reference position, orientation, and entry
time. Same-bay pairs must be disjoint in time or in their complete AABB. Because
the crane moves vertically, disjoint swept AABBs are a sufficient condition for
all polygon collision and entry/exit checks. Returned solutions still pass the
organizer checker before acceptance.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.environ.get("SUB", os.path.join(ROOT, "archive/submissions/submission_v81"))
if SUB not in sys.path:
    sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import check_feasibility  # noqa: E402

GEOM_SCALE = 10_000
LOAD_SCALE = 10_000


def _boxes(block: dict) -> list[tuple[int, int, int, int]]:
    out = []
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = M.bg._block_bbox(block, oi)
        out.append((math.floor(x0 * GEOM_SCALE),
                    math.floor(y0 * GEOM_SCALE),
                    math.ceil(x1 * GEOM_SCALE),
                    math.ceil(y1 * GEOM_SCALE)))
    return out


def _serial_hint(prob: dict, incumbent: dict) -> dict[int, int]:
    """Feasible model hint: incumbent geometry, but serialize each bay."""
    starts = {}
    for j in range(len(prob["bays"])):
        cursor = 0
        bids = sorted(
            (b for b, a in incumbent.items() if a["bay_id"] == j),
            key=lambda b: (prob["blocks"][b]["due_date"],
                           prob["blocks"][b]["release_time"], b),
        )
        for b in bids:
            cursor = max(cursor, int(prob["blocks"][b]["release_time"]))
            starts[b] = cursor
            cursor += int(prob["blocks"][b]["processing_time"])
    return starts


def solve(prob: dict, incumbent: dict, seconds: float, seed: int):
    blocks = prob["blocks"]
    bays = prob["bays"]
    n, nb = len(blocks), len(bays)
    boxes = [_boxes(block) for block in blocks]
    max_width = max(int(bay["width"]) for bay in bays)
    max_height = max(int(bay["height"]) for bay in bays)
    serial = _serial_hint(prob, incumbent)
    horizon = max(
        max(serial[b] + int(blocks[b]["processing_time"]) for b in range(n)),
        max(int(a["exit"]) for a in incumbent.values()),
    ) + 1

    model = cp_model.CpModel()
    bay_pick, orient = {}, {}
    x_ref, y_ref, start, end = {}, {}, {}, {}
    left, right, bottom, top = {}, {}, {}, {}
    for b, block in enumerate(blocks):
        bay_opts = []
        for j in range(nb):
            lit = model.NewBoolVar(f"bay_{b}_{j}")
            bay_pick[b, j] = lit
            bay_opts.append(lit)
        model.AddExactlyOne(bay_opts)

        orient_opts = []
        for oi in range(len(boxes[b])):
            lit = model.NewBoolVar(f"ori_{b}_{oi}")
            orient[b, oi] = lit
            orient_opts.append(lit)
        model.AddExactlyOne(orient_opts)

        x_ref[b] = model.NewIntVar(-max_width, 2 * max_width, f"px_{b}")
        y_ref[b] = model.NewIntVar(-max_height, 2 * max_height, f"py_{b}")
        left[b] = x_ref[b] * GEOM_SCALE + sum(
            boxes[b][oi][0] * orient[b, oi] for oi in range(len(boxes[b])))
        bottom[b] = y_ref[b] * GEOM_SCALE + sum(
            boxes[b][oi][1] * orient[b, oi] for oi in range(len(boxes[b])))
        right[b] = x_ref[b] * GEOM_SCALE + sum(
            boxes[b][oi][2] * orient[b, oi] for oi in range(len(boxes[b])))
        top[b] = y_ref[b] * GEOM_SCALE + sum(
            boxes[b][oi][3] * orient[b, oi] for oi in range(len(boxes[b])))

        for j, bay in enumerate(bays):
            selected = bay_pick[b, j]
            model.Add(left[b] >= 0).OnlyEnforceIf(selected)
            model.Add(bottom[b] >= 0).OnlyEnforceIf(selected)
            model.Add(right[b] <= int(bay["width"]) * GEOM_SCALE).OnlyEnforceIf(selected)
            model.Add(top[b] <= int(bay["height"]) * GEOM_SCALE).OnlyEnforceIf(selected)
            for oi, (x0, y0, x1, y1) in enumerate(boxes[b]):
                if (x1 - x0 > int(bay["width"]) * GEOM_SCALE
                        or y1 - y0 > int(bay["height"]) * GEOM_SCALE):
                    model.AddBoolOr([selected.Not(), orient[b, oi].Not()])

        release = int(block["release_time"])
        proc = int(block["processing_time"])
        start[b] = model.NewIntVar(release, horizon - proc, f"s_{b}")
        end[b] = model.NewIntVar(release + proc, horizon, f"e_{b}")
        model.Add(end[b] == start[b] + proc)

    for b in range(n):
        for c in range(b + 1, n):
            before_bc = model.NewBoolVar(f"tb_{b}_{c}")
            before_cb = model.NewBoolVar(f"tb_{c}_{b}")
            left_bc = model.NewBoolVar(f"xb_{b}_{c}")
            left_cb = model.NewBoolVar(f"xb_{c}_{b}")
            below_bc = model.NewBoolVar(f"yb_{b}_{c}")
            below_cb = model.NewBoolVar(f"yb_{c}_{b}")
            model.Add(end[b] <= start[c]).OnlyEnforceIf(before_bc)
            model.Add(end[c] <= start[b]).OnlyEnforceIf(before_cb)
            model.Add(right[b] <= left[c]).OnlyEnforceIf(left_bc)
            model.Add(right[c] <= left[b]).OnlyEnforceIf(left_cb)
            model.Add(top[b] <= bottom[c]).OnlyEnforceIf(below_bc)
            model.Add(top[c] <= bottom[b]).OnlyEnforceIf(below_cb)
            separation = [before_bc, before_cb, left_bc, left_cb, below_bc, below_cb]
            for j in range(nb):
                model.AddBoolOr(
                    [bay_pick[b, j].Not(), bay_pick[c, j].Not(), *separation])

    tard = []
    for b, block in enumerate(blocks):
        value = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(value, [end[b] - int(block["due_date"]), 0])
        tard.append(value)

    factors = M._bay_weights(bays)
    max_work = sum(int(block["workload"]) for block in blocks)
    load_cap = round(max(factors) * max_work * LOAD_SCALE) + 1
    loads = []
    for j in range(nb):
        load = model.NewIntVar(0, load_cap, f"load_{j}")
        model.Add(load == sum(
            round(factors[j] * blocks[b]["workload"] * LOAD_SCALE)
            * bay_pick[b, j] for b in range(n)))
        loads.append(load)
    z2_scaled = model.NewIntVar(0, load_cap, "z2_scaled")
    for j in range(nb):
        for k in range(nb):
            if j != k:
                model.Add(z2_scaled >= loads[j] - loads[k])
    z2 = model.NewIntVar(0, round(max(factors) * max_work) + 1, "z2")
    model.AddDivisionEquality(z2, z2_scaled, LOAD_SCALE)

    preference = sum(
        (max(blocks[b]["bay_preferences"])
         - blocks[b]["bay_preferences"][j]) * bay_pick[b, j]
        for b in range(n) for j in range(nb)
    )
    weights = prob["weights"]
    objective = (int(weights["w1"]) * sum(tard)
                 + int(weights["w2"]) * z2
                 + int(weights["w3"]) * preference)
    model.Minimize(objective)

    for b, old in incumbent.items():
        model.AddHint(bay_pick[b, old["bay_id"]], 1)
        model.AddHint(orient[b, int(old["orient_idx"])], 1)
        model.AddHint(x_ref[b], int(old["x"]))
        model.AddHint(y_ref[b], int(old["y"]))
        model.AddHint(start[b], serial[b])

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = 8
    solver.parameters.random_seed = seed
    solver.parameters.cp_model_presolve = True
    status = solver.Solve(model)
    tag = (f"{solver.StatusName(status)} obj={solver.ObjectiveValue():.0f} "
           f"bound={solver.BestObjectiveBound():.0f}")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, tag
    assignments = {}
    for b in range(n):
        j = next(j for j in range(nb) if solver.Value(bay_pick[b, j]))
        oi = next(oi for oi in range(len(boxes[b])) if solver.Value(orient[b, oi]))
        entry = int(solver.Value(start[b]))
        assignments[b] = {
            "block_id": b,
            "bay_id": j,
            "x": int(solver.Value(x_ref[b])),
            "y": int(solver.Value(y_ref[b])),
            "orient_idx": oi,
            "entry": entry,
            "exit": entry + int(blocks[b]["processing_time"]),
        }
    return assignments, tag


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("instance")
    parser.add_argument("incumbent")
    parser.add_argument("seconds", nargs="?", type=float, default=300.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out")
    args = parser.parse_args()

    prob = json.load(open(args.instance))
    incumbent, _, _, _ = M._parse_solution(prob, json.load(open(args.incumbent)))
    incumbent_solution = {"operations": M._build_operations(incumbent)}
    incumbent_result = check_feasibility(prob, incumbent_solution)
    started = time.monotonic()
    assignments, tag = solve(prob, incumbent, args.seconds, args.seed)
    print(f"solve {tag} elapsed={time.monotonic() - started:.1f}s", flush=True)
    best_solution, best_result = incumbent_solution, incumbent_result
    if assignments is not None:
        solution = {"operations": M._build_operations(assignments)}
        result = check_feasibility(prob, solution)
        print(
            f"checker feasible={result['feasible']} stage={result['stage']} "
            f"obj={result.get('objective')} Z1={result.get('obj1')}",
            flush=True,
        )
        if result["feasible"] and result["objective"] < best_result["objective"]:
            best_solution, best_result = solution, result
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
