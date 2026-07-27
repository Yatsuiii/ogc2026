"""From-empty conservative conflict-graph assignment and scheduling master.

Each block receives one deterministic low-discrepancy placement in every fitting bay.
Exact geometry checks precompute which placement pairs cannot coexist.  CP-SAT then
jointly chooses bays and schedules intervals, forcing incompatible pairs to be time
disjoint.  This is conservative for directional crane conflicts but checker-safe.

Usage: conflict_graph_master.py SUB_DIR INSTANCE BUDGET OUTPUT
Env: CGM_SEED=0 CGM_WORKERS=4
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
import cpsat_repair as cr  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

BUDGET = float(BUDGET_S)
SEED = int(os.environ.get("CGM_SEED", "0"))
WORKERS = int(os.environ.get("CGM_WORKERS", "4"))
EXACT = os.environ.get("CGM_EXACT", "1") == "1"


def halton(index: int, base: int) -> float:
    value, factor = 0.0, 1.0
    while index:
        factor /= base
        value += factor * (index % base)
        index //= base
    return value


def choose_placement(blocks: list[dict], bid: int, bay: Bay, bay_id: int):
    block = blocks[bid]
    choices = []
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = bg._block_bbox(block, oi)
        xmin, xmax = math.ceil(-x0), math.floor(bay.width - x1)
        ymin, ymax = math.ceil(-y0), math.floor(bay.height - y1)
        if xmax >= xmin and ymax >= ymin:
            choices.append(((x1 - x0) * (y1 - y0), oi, xmin, xmax, ymin, ymax))
    if not choices:
        return None
    _area, oi, xmin, xmax, ymin, ymax = min(choices)
    index = 1 + bid + SEED * len(blocks) + bay_id * 104729
    x = xmin + round(halton(index, 2) * (xmax - xmin))
    y = ymin + round(halton(index, 3) * (ymax - ymin))
    placed = cr._blk(blocks, bid, x, y, oi)
    if not bay.contains_block(placed):
        return None
    return x, y, oi, placed


def add_objective(model, prob, pick, ex, loads, horizon):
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
        for j in range(len(prob["bays"])):
            if (bid, j) in pick:
                pref.append(int(best - block["bay_preferences"][j]) * pick[bid, j])
    w = prob["weights"]
    objective = int(w["w1"]) * sum(tard) + int(w["w2"]) * z2 + int(w["w3"]) * sum(pref)
    model.Minimize(objective)
    return objective


def main() -> None:
    with open(INSTANCE_PATH, encoding="utf-8") as fh:
        prob = json.load(fh)
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    n, nb = len(blocks), len(bays)
    placements = {}
    for bid in range(n):
        for j, bay in enumerate(bays):
            found = choose_placement(blocks, bid, bay, j)
            if found is not None:
                placements[bid, j] = found
        if not any(key[0] == bid for key in placements):
            raise RuntimeError(f"block {bid} fits no bay")

    started = time.monotonic()
    conflicts = []
    for j, bay in enumerate(bays):
        ids = [bid for bid in range(n) if (bid, j) in placements]
        for pos, bid in enumerate(ids):
            xb = placements[bid, j][3]
            for other in ids[pos + 1:]:
                flags = cr._geo_flags(bay, xb, placements[other, j][3])
                if any(flags):
                    conflicts.append((bid, other, j, flags))
    build_time = time.monotonic() - started

    model = cp_model.CpModel()
    horizon = int(max(block["release_time"] for block in blocks)
                  + sum(block["processing_time"] for block in blocks) + 1)
    pick, ent, ex = {}, {}, {}
    for bid, block in enumerate(blocks):
        rel, proc = int(block["release_time"]), int(block["processing_time"])
        ent[bid] = model.NewIntVar(rel, horizon - proc, f"e_{bid}")
        ex[bid] = model.NewIntVar(rel + proc, horizon, f"x_{bid}")
        model.Add(ex[bid] == ent[bid] + proc)
        lits = []
        for j in range(nb):
            if (bid, j) in placements:
                pick[bid, j] = model.NewBoolVar(f"p_{bid}_{j}")
                lits.append(pick[bid, j])
        model.AddExactlyOne(lits)
    if EXACT:
        cmp = cr._Cmp(model)
        cond_cache = {}
        for bid, other, j, flags in conflicts:
            pair = (bid, other)
            cond = cond_cache.get(pair)
            if cond is None:
                cond = cr._pair_conds(cmp, ent[bid], ex[bid], bid,
                                      ent[other], ex[other], other)
                cond_cache[pair] = cond
            for flag, name in zip(flags, cr._KEYS):
                if flag:
                    cr._gate(model, [pick[bid, j], pick[other, j]], cond[name])
    else:
        for bid, other, j, _flags in conflicts:
            order = model.NewBoolVar("")
            model.Add(ex[bid] <= ent[other]).OnlyEnforceIf(
                [pick[bid, j], pick[other, j], order])
            model.Add(ex[other] <= ent[bid]).OnlyEnforceIf(
                [pick[bid, j], pick[other, j], order.Not()])

    total_load = sum(int(block["workload"]) for block in blocks)
    loads = []
    for j in range(nb):
        load = model.NewIntVar(0, total_load, f"load_{j}")
        model.Add(load == sum(int(blocks[bid]["workload"]) * pick[bid, j]
                              for bid in range(n) if (bid, j) in pick))
        loads.append(load)
    objective = add_objective(model, prob, pick, ex, loads, horizon)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1, BUDGET - build_time)
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719 + SEED
    print(f"CGM {prob.get('name')} seed={SEED} exact={EXACT} placements={len(placements)} "
          f"conflicts={len(conflicts)} build={build_time:.1f}s solve={BUDGET-build_time:.1f}s", flush=True)
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f"FINAL {solver.StatusName(status)}", flush=True)
        return
    assignments = {}
    for bid in range(n):
        for j in range(nb):
            if (bid, j) in pick and solver.Value(pick[bid, j]):
                x, y, oi, _blk = placements[bid, j]
                assignments[bid] = {"block_id": bid, "bay_id": j, "x": x, "y": y,
                                    "orient_idx": oi, "entry": solver.Value(ent[bid]),
                                    "exit": solver.Value(ex[bid])}
                break
    solution = {"operations": core._build_operations(assignments)}
    checked = check_feasibility(prob, solution)
    print(f"solver={solver.StatusName(status)} model={solver.Value(objective):,} "
          f"checker={checked['feasible']} stage={checked['stage']} time={time.monotonic()-started:.1f}s", flush=True)
    if checked["feasible"]:
        with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
            json.dump(solution, fh, separators=(",", ":"))
        print(f"FINAL objective={checked['objective']:,.0f} Z1={checked['obj1']:.0f} "
              f"Z2={checked['obj2']:.0f} Z3={checked['obj3']:.0f}", flush=True)
    else:
        print("violations:", *checked["violations"][:5], sep="\n  ", flush=True)


if __name__ == "__main__":
    main()
