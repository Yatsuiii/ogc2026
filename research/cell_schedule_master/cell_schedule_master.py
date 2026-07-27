"""From-empty CP-SAT scheduler over disjoint physical bay cells.

Each bay is partitioned into a fixed rectangular grid.  A block chooses one cell
that contains one of its orientations and occupies that cell as a unary interval.
Cell rectangles are disjoint, so blocks in different cells cannot collide or block
each other's crane path; blocks in one cell never overlap in time.

Usage: cell_schedule_master.py SUB_DIR INSTANCE BUDGET OUTPUT
Env: CSM_GRIDS="2x1,6x2,10x2" CSM_WORKERS=4
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

if len(sys.argv) != 5:
    raise SystemExit(__doc__)

SUB_DIR, INSTANCE_PATH, BUDGET_S, OUTPUT_PATH = sys.argv[1:]
sys.path.insert(0, os.path.abspath(SUB_DIR))

import baseline_greedy as bg  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402

BUDGET = float(BUDGET_S)
WORKERS = int(os.environ.get("CSM_WORKERS", "4"))
GRID_SPEC = os.environ.get("CSM_GRIDS", "2x1,6x2,10x2")


def parse_grids(nb: int) -> list[tuple[int, int]]:
    grids = []
    for item in GRID_SPEC.split(","):
        cols, rows = item.lower().split("x")
        grids.append((int(cols), int(rows)))
    if len(grids) != nb:
        raise ValueError(f"CSM_GRIDS has {len(grids)} layouts for {nb} bays")
    return grids


def cells(bay: Bay, cols: int, rows: int) -> list[tuple[int, int, int, int]]:
    out = []
    for row in range(rows):
        y0 = math.floor(row * bay.height / rows)
        y1 = math.floor((row + 1) * bay.height / rows)
        for col in range(cols):
            x0 = math.floor(col * bay.width / cols)
            x1 = math.floor((col + 1) * bay.width / cols)
            out.append((x0, y0, x1, y1))
    return out


def placement(block: dict, bay: Bay, rect: tuple[int, int, int, int], bid: int):
    rx0, ry0, rx1, ry1 = rect
    choices = []
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = bg._block_bbox(block, oi)
        width, height = x1 - x0, y1 - y0
        if width > rx1 - rx0 + 1e-9 or height > ry1 - ry0 + 1e-9:
            continue
        px = math.ceil(rx0 - x0 + ((rx1 - rx0) - width) / 2)
        py = math.ceil(ry0 - y0 + ((ry1 - ry0) - height) / 2)
        blk = Block(block_id=bid, block_data=block, x=px, y=py, orient_idx=oi)
        bx0, by0, bx1, by1 = blk.bounding_rect()
        if (bx0 >= rx0 - 1e-8 and by0 >= ry0 - 1e-8
                and bx1 <= rx1 + 1e-8 and by1 <= ry1 + 1e-8
                and bay.contains_block(blk)):
            choices.append((width * height, px, py, oi))
    if not choices:
        return None
    _area, px, py, oi = min(choices)
    return px, py, oi


def add_objective(model, prob, options, pick, ex, loads, horizon):
    tard = []
    for bid, block in enumerate(prob["blocks"]):
        value = model.NewIntVar(0, horizon, f"t_{bid}")
        model.AddMaxEquality(value, [ex[bid] - int(block["due_date"]), 0])
        tard.append(value)

    areas = [bay["width"] * bay["height"] for bay in prob["bays"]]
    avg = sum(areas) / len(areas)
    scale = 1000
    factors = [round(scale * avg / area) for area in areas]
    total_load = sum(int(block["workload"]) for block in prob["blocks"])
    z2s = model.NewIntVar(0, total_load * max(factors), "z2s")
    for a in range(len(loads)):
        for b in range(a + 1, len(loads)):
            model.Add(z2s >= factors[a] * loads[a] - factors[b] * loads[b])
            model.Add(z2s >= factors[b] * loads[b] - factors[a] * loads[a])
    z2 = model.NewIntVar(0, total_load * 2, "z2")
    model.AddDivisionEquality(z2, z2s, scale)

    pref = []
    for bid, block in enumerate(prob["blocks"]):
        best = max(block["bay_preferences"])
        for oi, option in enumerate(options[bid]):
            pref.append(int(best - block["bay_preferences"][option[0]]) * pick[bid, oi])
    w = prob["weights"]
    objective = int(w["w1"]) * sum(tard) + int(w["w2"]) * z2 + int(w["w3"]) * sum(pref)
    model.Minimize(objective)
    return objective


def main() -> None:
    with open(INSTANCE_PATH, encoding="utf-8") as fh:
        prob = json.load(fh)
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    grids = parse_grids(len(bays))
    cell_sets = [cells(bay, *grid) for bay, grid in zip(bays, grids)]

    # option = (bay, cell, x, y, orient)
    options = {}
    for bid, block in enumerate(prob["blocks"]):
        row = []
        for j, bay_cells in enumerate(cell_sets):
            for ci, rect in enumerate(bay_cells):
                found = placement(block, bays[j], rect, bid)
                if found is not None:
                    row.append((j, ci, *found))
        if not row:
            raise RuntimeError(f"block {bid} fits no cell under {grids}")
        options[bid] = row

    model = cp_model.CpModel()
    horizon = int(max(block["release_time"] for block in prob["blocks"])
                  + sum(block["processing_time"] for block in prob["blocks"]) + 1)
    pick, ent, ex = {}, {}, {}
    machine_intervals = {(j, ci): [] for j, row in enumerate(cell_sets)
                         for ci in range(len(row))}
    for bid, block in enumerate(prob["blocks"]):
        rel, proc = int(block["release_time"]), int(block["processing_time"])
        ent[bid] = model.NewIntVar(rel, horizon - proc, f"e_{bid}")
        ex[bid] = model.NewIntVar(rel + proc, horizon, f"x_{bid}")
        model.Add(ex[bid] == ent[bid] + proc)
        lits = []
        for oi, option in enumerate(options[bid]):
            lit = model.NewBoolVar(f"p_{bid}_{oi}")
            pick[bid, oi] = lit
            lits.append(lit)
            interval = model.NewOptionalIntervalVar(ent[bid], proc, ex[bid], lit,
                                                    f"i_{bid}_{oi}")
            machine_intervals[option[:2]].append(interval)
        model.AddExactlyOne(lits)
    for intervals in machine_intervals.values():
        model.AddNoOverlap(intervals)

    total_load = sum(int(block["workload"]) for block in prob["blocks"])
    loads = []
    for j in range(len(bays)):
        load = model.NewIntVar(0, total_load, f"load_{j}")
        model.Add(load == sum(
            int(prob["blocks"][bid]["workload"]) * pick[bid, oi]
            for bid in range(len(prob["blocks"]))
            for oi, option in enumerate(options[bid]) if option[0] == j
        ))
        loads.append(load)
    objective = add_objective(model, prob, options, pick, ex, loads, horizon)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = BUDGET
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719
    print(f"CSM {prob.get('name')} grids={grids} machines={sum(map(len, cell_sets))} "
          f"options={sum(map(len, options.values()))} budget={BUDGET:.0f}s", flush=True)
    started = time.monotonic()
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f"FINAL {solver.StatusName(status)} time={time.monotonic()-started:.1f}s", flush=True)
        return
    assignments = {}
    for bid in range(len(prob["blocks"])):
        for oi, (j, _ci, x, y, orient) in enumerate(options[bid]):
            if solver.Value(pick[bid, oi]):
                assignments[bid] = {"block_id": bid, "bay_id": j, "x": x, "y": y,
                                    "orient_idx": orient, "entry": solver.Value(ent[bid]),
                                    "exit": solver.Value(ex[bid])}
                break
    solution = {"operations": core._build_operations(assignments)}
    checked = check_feasibility(prob, solution)
    print(f"solver={solver.StatusName(status)} model={solver.Value(objective):,} "
          f"checker={checked['feasible']} stage={checked['stage']} "
          f"time={time.monotonic()-started:.1f}s", flush=True)
    if checked["feasible"]:
        with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
            json.dump(solution, fh, separators=(",", ":"))
        print(f"FINAL objective={checked['objective']:,.0f} Z1={checked['obj1']:.0f} "
              f"Z2={checked['obj2']:.0f} Z3={checked['obj3']:.0f}", flush=True)
    else:
        print("violations:", *checked["violations"][:5], sep="\n  ", flush=True)


if __name__ == "__main__":
    main()
