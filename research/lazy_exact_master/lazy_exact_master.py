"""Memory-bounded from-empty placement-and-time master.

The model starts with a small, diverse placement menu and no pair geometry.  After
each solve, only geometrically dangerous placement pairs selected by that solution
are added as exact Stage-5 timing gates.  The placement menu never widens, so model
growth is proportional to visited pairs rather than all block/candidate products.

Usage:
    lazy_exact_master.py SUBMISSION_DIR INSTANCE_JSON BUDGET_S OUTPUT_JSON
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time

if len(sys.argv) != 5:
    raise SystemExit(__doc__)

SUB_DIR, INSTANCE_PATH, BUDGET_S, OUTPUT_PATH = sys.argv[1:]
sys.path.insert(0, os.path.abspath(SUB_DIR))

import baseline_greedy as bg  # noqa: E402
import cpsat_repair as cr  # noqa: E402
import full_cpsat as fc  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

BUDGET = float(BUDGET_S)
PER_BAY = int(os.environ.get("LEM_PER_BAY", "8"))
WORKERS = int(os.environ.get("LEM_WORKERS", "2"))
SLICE = float(os.environ.get("LEM_SLICE", "25"))
MAX_ROUNDS = int(os.environ.get("LEM_ROUNDS", "30"))
LOG = os.environ.get("LEM_LOG", "1") == "1"
BLOCK_RE = re.compile(r"block (\d+)")


def _spread(lo: int, hi: int) -> list[int]:
    if hi < lo:
        return []
    mid = (lo + hi) // 2
    q1 = (3 * lo + hi) // 4
    q3 = (lo + 3 * hi) // 4
    return list(dict.fromkeys((lo, hi, mid, q1, q3)))


def _orient_positions(block: dict, bay: Bay, oi: int) -> list[tuple[int, int, int]]:
    x0, y0, x1, y1 = bg._block_bbox(block, oi)
    xmin, xmax = math.ceil(-x0), math.floor(bay.width - x1)
    ymin, ymax = math.ceil(-y0), math.floor(bay.height - y1)
    xs, ys = _spread(xmin, xmax), _spread(ymin, ymax)
    if not xs or not ys:
        return []
    # Corners first, then centre/edge points.  Interleave extremes so a tiny cap
    # still spans the bay instead of taking adjacent row-major grid points.
    points = [
        (xs[0], ys[0]), (xs[-1], ys[-1]), (xs[0], ys[-1]), (xs[-1], ys[0]),
        (xs[len(xs) // 2], ys[len(ys) // 2]),
        (xs[len(xs) // 2], ys[0]), (xs[len(xs) // 2], ys[-1]),
        (xs[0], ys[len(ys) // 2]), (xs[-1], ys[len(ys) // 2]),
    ]
    return [(x, y, oi) for x, y in dict.fromkeys(points)]


def build_candidates(prob: dict, bays: list[Bay]) -> dict[int, dict[int, list[tuple[int, int, int]]]]:
    candidates: dict[int, dict[int, list[tuple[int, int, int]]]] = {}
    for bid, block in enumerate(prob["blocks"]):
        candidates[bid] = {}
        for j, bay in enumerate(bays):
            by_orient = [_orient_positions(block, bay, oi)
                         for oi in range(len(block["shape"]))]
            out: list[tuple[int, int, int]] = []
            depth = 0
            while len(out) < PER_BAY and any(depth < len(row) for row in by_orient):
                for row in by_orient:
                    if depth < len(row):
                        key = row[depth]
                        if bay.contains_block(cr._blk(prob["blocks"], bid, *key)):
                            out.append(key)
                            if len(out) >= PER_BAY:
                                break
                depth += 1
            candidates[bid][j] = out
        if not any(candidates[bid].values()):
            raise RuntimeError(f"block {bid} has no individually valid placement")
    return candidates


def add_objective(model: cp_model.CpModel, prob: dict, candidates: dict,
                  pick: dict, ent: dict, ex: dict, horizon: int):
    blocks, bays = prob["blocks"], prob["bays"]
    n, nb = len(blocks), len(bays)
    tard = []
    for bid, block in enumerate(blocks):
        value = model.NewIntVar(0, horizon, f"t_{bid}")
        model.AddMaxEquality(value, [ex[bid] - int(block["due_date"]), 0])
        tard.append(value)

    total_load = int(sum(block["workload"] for block in blocks))
    loads = []
    for j in range(nb):
        load = model.NewIntVar(0, total_load, f"load_{j}")
        model.Add(load == sum(
            int(blocks[bid]["workload"]) * pick[bid, j, ci]
            for bid in range(n) for ci in range(len(candidates[bid][j]))
        ))
        loads.append(load)

    areas = [bay["width"] * bay["height"] for bay in bays]
    avg_area = sum(areas) / nb
    scale = 1000
    factors = [round(scale * avg_area / area) for area in areas]
    imbalance_scaled = model.NewIntVar(0, total_load * max(factors), "z2_scaled")
    for a in range(nb):
        for b in range(a + 1, nb):
            model.Add(imbalance_scaled >= factors[a] * loads[a] - factors[b] * loads[b])
            model.Add(imbalance_scaled >= factors[b] * loads[b] - factors[a] * loads[a])
    imbalance = model.NewIntVar(0, total_load * 2, "z2")
    model.AddDivisionEquality(imbalance, imbalance_scaled, scale)

    pref_terms = []
    for bid, block in enumerate(blocks):
        best = max(block["bay_preferences"])
        for j in range(nb):
            loss = int(best - block["bay_preferences"][j])
            pref_terms.extend(loss * pick[bid, j, ci]
                              for ci in range(len(candidates[bid][j])))
    weights = prob["weights"]
    objective = (int(weights["w1"]) * sum(tard)
                 + int(weights["w2"]) * imbalance
                 + int(weights["w3"]) * sum(pref_terms))
    model.Minimize(objective)
    return objective


def selected_assignments(solver: cp_model.CpSolver, candidates: dict, pick: dict,
                         ent: dict, ex: dict, n: int, nb: int) -> tuple[dict, dict]:
    assignments, selected = {}, {}
    for bid in range(n):
        for j in range(nb):
            for ci, (x, y, oi) in enumerate(candidates[bid][j]):
                if solver.Value(pick[bid, j, ci]):
                    assignments[bid] = {
                        "block_id": bid, "bay_id": j, "x": x, "y": y,
                        "orient_idx": oi, "entry": solver.Value(ent[bid]),
                        "exit": solver.Value(ex[bid]),
                    }
                    selected[bid] = (j, ci)
    return assignments, selected


def violation_pairs(violations: list[str]) -> set[tuple[int, int]]:
    pairs = set()
    for message in violations:
        ids = list(dict.fromkeys(int(value) for value in BLOCK_RE.findall(message)))
        if len(ids) == 2 and ids[0] != ids[1]:
            pairs.add(tuple(sorted(ids)))
    return pairs


def add_full_pair_cuts(model: cp_model.CpModel, cmp: cr._Cmp, prob: dict,
                       bays: list[Bay], candidates: dict, pick: dict,
                       ent: dict, ex: dict, pairs: set[tuple[int, int]],
                       known: set[tuple[int, int]]) -> int:
    added = 0
    for bid, other in sorted(pairs - known):
        cond = cr._pair_conds(cmp, ent[bid], ex[bid], bid,
                              ent[other], ex[other], other)
        for j, bay in enumerate(bays):
            if candidates[bid][j] and candidates[other][j]:
                fc._add_pair(model, prob["blocks"], bay, candidates, pick,
                             cond, bid, other, j)
        known.add((bid, other))
        added += 1
    return added


def main() -> None:
    with open(INSTANCE_PATH, encoding="utf-8") as fh:
        prob = json.load(fh)
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    candidates = build_candidates(prob, bays)
    n, nb = len(prob["blocks"]), len(bays)
    horizon = int(max(block["release_time"] for block in prob["blocks"])
                  + sum(block["processing_time"] for block in prob["blocks"]) + 1)

    model = cp_model.CpModel()
    cmp = cr._Cmp(model)
    pick, ent, ex = fc._add_vars(model, prob["blocks"], candidates, n, nb, horizon)
    objective = add_objective(model, prob, candidates, pick, ent, ex, horizon)
    known: set[tuple[int, int]] = set()
    deadline = time.monotonic() + BUDGET
    best = None

    print(f"LEM {prob.get('name')} n={n} candidates={sum(len(v) for row in candidates.values() for v in row.values())} "
          f"per_bay={PER_BAY} horizon={horizon} budget={BUDGET:.0f}s", flush=True)
    for round_i in range(1, MAX_ROUNDS + 1):
        remaining = deadline - time.monotonic()
        if remaining < 2:
            break
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = min(SLICE, remaining - 1)
        solver.parameters.num_search_workers = WORKERS
        solver.parameters.random_seed = 1729 + round_i
        started = time.monotonic()
        status = solver.Solve(model)
        elapsed = time.monotonic() - started
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            print(f"round={round_i} status={solver.StatusName(status)} time={elapsed:.1f}s "
                  f"cuts={len(known)}", flush=True)
            break
        assignments, _selected = selected_assignments(
            solver, candidates, pick, ent, ex, n, nb)
        solution = {"operations": core._build_operations(assignments)}
        checked = check_feasibility(prob, solution)
        model_obj = solver.Value(objective)
        if checked["feasible"]:
            if best is None or checked["objective"] < best[0]:
                best = (checked["objective"], solution, checked)
                with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
                    json.dump(solution, fh, separators=(",", ":"))
            print(f"round={round_i} FEASIBLE model={model_obj:,} real={checked['objective']:,.0f} "
                  f"Z1={checked['obj1']:.0f} Z2={checked['obj2']:.0f} Z3={checked['obj3']:.0f} "
                  f"cuts={len(known)} time={elapsed:.1f}s", flush=True)
            model.Add(objective <= int(checked["objective"]) - 1)
        added = add_full_pair_cuts(model, cmp, prob, bays, candidates, pick, ent, ex,
                                   violation_pairs(checked["violations"]), known)
        if LOG:
            print(f"round={round_i} status={solver.StatusName(status)} model={model_obj:,} "
                  f"checker_stage={checked['stage']} new_pairs={added} total={len(known)} "
                  f"time={elapsed:.1f}s", flush=True)
        if added == 0 and not checked["feasible"]:
            print("no new exact cut explains checker failure; stopping", flush=True)
            break
    if best is None:
        print("FINAL no checker-feasible solution", flush=True)
    else:
        rc = best[2]
        print(f"FINAL objective={best[0]:,.0f} Z1={rc['obj1']:.0f} "
              f"Z2={rc['obj2']:.0f} Z3={rc['obj3']:.0f} output={OUTPUT_PATH}", flush=True)


if __name__ == "__main__":
    main()
