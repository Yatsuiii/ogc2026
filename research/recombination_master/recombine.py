"""Exact two-parent placement recombination with joint retiming of disagreements.

Usage: recombine.py SUB_DIR INSTANCE CORE_SOL ALT_SOL BUDGET OUTPUT

Blocks whose placement is identical in both parents stay fixed, including their timing.
Only disagreement blocks are retimed and choose between the two parent placements.  This
keeps the model proportional to parent distance while retaining the core as a guaranteed
feasible incumbent.
"""
from __future__ import annotations

import json
import os
import sys
import time

if len(sys.argv) != 7:
    raise SystemExit(__doc__)

SUB_DIR, INSTANCE_PATH, CORE_PATH, ALT_PATH, BUDGET_S, OUTPUT_PATH = sys.argv[1:]
sys.path.insert(0, os.path.abspath(SUB_DIR))

import cpsat_repair as cr  # noqa: E402
import baseline_greedy as bg  # noqa: E402
import _v95_core as core  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

BUDGET = float(BUDGET_S)
WORKERS = int(os.environ.get("RCM_WORKERS", "4"))
EXPAND_TOP = int(os.environ.get("RCM_EXPAND_TOP", "0"))
EXPAND_CAP = int(os.environ.get("RCM_EXPAND_CAP", "3"))


def _place_key(a: dict) -> tuple[int, int, int, int]:
    return (int(a["bay_id"]), int(a["x"]), int(a["y"]), int(a["orient_idx"]))


def _add_vars(model, blocks, candidates, movable, horizon):
    pick, ent, ex = {}, {}, {}
    for bid in movable:
        opts = candidates[bid]
        for ci in range(len(opts)):
            pick[bid, ci] = model.NewBoolVar(f"p_{bid}_{ci}")
        model.AddExactlyOne(pick[bid, ci] for ci in range(len(opts)))
        rel = int(blocks[bid]["release_time"])
        proc = int(blocks[bid]["processing_time"])
        ent[bid] = model.NewIntVar(rel, horizon, f"e_{bid}")
        ex[bid] = model.NewIntVar(rel + proc, horizon, f"x_{bid}")
        model.Add(ex[bid] >= ent[bid] + proc)
    return pick, ent, ex


def _add_movable_pair(model, cmp, blocks, bays, candidates, pick, ent, ex, bid, other):
    cond = cr._pair_conds(cmp, ent[bid], ex[bid], bid,
                          ent[other], ex[other], other)
    for ci, (bay_id, x1, y1, o1) in enumerate(candidates[bid]):
        first = cr._blk(blocks, bid, x1, y1, o1)
        for ck, (other_bay, x2, y2, o2) in enumerate(candidates[other]):
            if bay_id != other_bay:
                continue
            second = cr._blk(blocks, other, x2, y2, o2)
            flags = cr._geo_flags(bays[bay_id], first, second)
            for flag, key in zip(flags, cr._KEYS):
                if flag:
                    cr._gate(model, [pick[bid, ci], pick[other, ck]], cond[key])


def _add_fixed_pair(model, cmp, blocks, bays, candidates, pick, ent, ex,
                    bid, other, fixed):
    assignment = fixed[other]
    cond = cr._pair_conds(cmp, ent[bid], ex[bid], bid,
                          int(assignment["entry"]), int(assignment["exit"]), other)
    fixed_block = cr._blk(blocks, other, assignment["x"], assignment["y"],
                          assignment["orient_idx"])
    for ci, (bay_id, x, y, orient) in enumerate(candidates[bid]):
        if bay_id != assignment["bay_id"]:
            continue
        flags = cr._geo_flags(bays[bay_id], cr._blk(blocks, bid, x, y, orient),
                              fixed_block)
        for flag, key in zip(flags, cr._KEYS):
            if flag:
                cr._gate(model, [pick[bid, ci]], cond[key])


def _objective(model, prob, candidates, movable, fixed, pick, ex, horizon):
    blocks, bays = prob["blocks"], prob["bays"]
    fixed_tard = sum(max(0, int(a["exit"]) - int(blocks[bid]["due_date"]))
                     for bid, a in fixed.items())
    tard = []
    for bid in movable:
        value = model.NewIntVar(0, horizon, f"t_{bid}")
        model.AddMaxEquality(value, [ex[bid] - int(blocks[bid]["due_date"]), 0])
        tard.append(value)

    total_load = sum(int(block["workload"]) for block in blocks)
    fixed_load = [0] * len(bays)
    for bid, a in fixed.items():
        fixed_load[a["bay_id"]] += int(blocks[bid]["workload"])
    loads = []
    for bay_id in range(len(bays)):
        load = model.NewIntVar(0, total_load, f"load_{bay_id}")
        terms = [int(blocks[bid]["workload"]) * pick[bid, ci]
                 for bid in movable for ci, opt in enumerate(candidates[bid])
                 if opt[0] == bay_id]
        model.Add(load == fixed_load[bay_id] + sum(terms))
        loads.append(load)

    areas = [bay["width"] * bay["height"] for bay in bays]
    average = sum(areas) / len(areas)
    scale = 1000
    factors = [round(scale * average / area) for area in areas]
    z2_scaled = model.NewIntVar(0, total_load * max(factors), "z2_scaled")
    for left in range(len(bays)):
        for right in range(left + 1, len(bays)):
            model.Add(z2_scaled >= factors[left] * loads[left] - factors[right] * loads[right])
            model.Add(z2_scaled >= factors[right] * loads[right] - factors[left] * loads[left])
    z2 = model.NewIntVar(0, total_load * 2, "z2")
    model.AddDivisionEquality(z2, z2_scaled, scale)

    fixed_pref = 0
    for bid, a in fixed.items():
        prefs = blocks[bid]["bay_preferences"]
        fixed_pref += int(max(prefs) - prefs[a["bay_id"]])
    pref_terms = []
    for bid in movable:
        prefs = blocks[bid]["bay_preferences"]
        best = max(prefs)
        pref_terms.extend(int(best - prefs[opt[0]]) * pick[bid, ci]
                          for ci, opt in enumerate(candidates[bid]))
    weights = prob["weights"]
    expr = (int(weights["w1"]) * (fixed_tard + sum(tard))
            + int(weights["w2"]) * z2
            + int(weights["w3"]) * (fixed_pref + sum(pref_terms)))
    model.Minimize(expr)
    return expr


def main() -> None:
    prob = json.load(open(INSTANCE_PATH, encoding="utf-8"))
    core_sol = json.load(open(CORE_PATH, encoding="utf-8"))
    alt_paths = ALT_PATH.split(",")
    alt_solutions = [json.load(open(path, encoding="utf-8")) for path in alt_paths]
    core_rc = check_feasibility(prob, core_sol)
    alt_results = [check_feasibility(prob, solution) for solution in alt_solutions]
    if not core_rc["feasible"] or not all(result["feasible"] for result in alt_results):
        raise RuntimeError(
            f"infeasible parent: core={core_rc['stage']} "
            f"alts={[result['stage'] for result in alt_results]}"
        )
    core_a, *_ = core._parse_solution(prob, core_sol)
    alt_assignments = [core._parse_solution(prob, solution)[0]
                       for solution in alt_solutions]
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]

    if EXPAND_TOP:
        movable = sorted(
            range(len(blocks)),
            key=lambda bid: max(0, core_a[bid]["exit"] - blocks[bid]["due_date"]),
            reverse=True,
        )[:EXPAND_TOP]
    else:
        movable = [bid for bid in range(len(blocks))
                   if any(_place_key(core_a[bid]) != _place_key(alt[bid])
                          for alt in alt_assignments)]
    fixed = {bid: dict(core_a[bid]) for bid in range(len(blocks)) if bid not in movable}
    placed = [[] for _ in bays]
    placed_aabbs = [[] for _ in bays]
    for bid, assignment in core_a.items():
        block = cr._blk(blocks, bid, assignment["x"], assignment["y"],
                        assignment["orient_idx"])
        placed[assignment["bay_id"]].append(block)
        placed_aabbs[assignment["bay_id"]].append(block.bounding_rect())
    candidates = {}
    for bid in movable:
        candidates[bid] = []
        for assignment in (core_a[bid], *(alt[bid] for alt in alt_assignments)):
            key = _place_key(assignment)
            if key not in candidates[bid]:
                candidates[bid].append(key)
        if EXPAND_TOP:
            for bay_id, bay in enumerate(bays):
                for orient in range(len(blocks[bid]["shape"])):
                    bbox = bg._block_bbox(blocks[bid], orient)
                    positions = core._gen_candidates(
                        bay, placed[bay_id], placed_aabbs[bay_id], bbox
                    )[:EXPAND_CAP]
                    for x, y in positions:
                        key = (bay_id, int(x), int(y), orient)
                        if (key not in candidates[bid]
                                and bay.contains_block(cr._blk(blocks, bid, x, y, orient))):
                            candidates[bid].append(key)

    model = cp_model.CpModel()
    cmp = cr._Cmp(model)
    horizon = max(a["exit"] for a in core_a.values()) + 20
    pick, ent, ex = _add_vars(model, blocks, candidates, movable, horizon)
    started = time.monotonic()
    for index, bid in enumerate(movable):
        for other in movable[index + 1:]:
            _add_movable_pair(model, cmp, blocks, bays, candidates, pick, ent, ex,
                              bid, other)
        for other in fixed:
            _add_fixed_pair(model, cmp, blocks, bays, candidates, pick, ent, ex,
                            bid, other, fixed)
    expr = _objective(model, prob, candidates, movable, fixed, pick, ex, horizon)
    for bid in movable:
        core_key = _place_key(core_a[bid])
        model.AddHint(pick[bid, candidates[bid].index(core_key)], 1)
        model.AddHint(ent[bid], int(core_a[bid]["entry"]))
        model.AddHint(ex[bid], int(core_a[bid]["exit"]))
    build_time = time.monotonic() - started
    print(f"RCM {prob.get('name')} core={core_rc['objective']:,.0f} "
          f"alts={len(alt_results)} best_alt={min(r['objective'] for r in alt_results):,.0f} "
          f"movable={len(movable)} expand={EXPAND_TOP}/{EXPAND_CAP} "
          f"columns={sum(map(len, candidates.values()))} build={build_time:.1f}s", flush=True)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1, BUDGET - build_time)
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f"FINAL {solver.StatusName(status)}", flush=True)
        return

    assignments = {bid: dict(a) for bid, a in fixed.items()}
    changed = 0
    for bid in movable:
        for ci, (bay_id, x, y, orient) in enumerate(candidates[bid]):
            if solver.Value(pick[bid, ci]):
                assignments[bid] = {"block_id": bid, "bay_id": bay_id, "x": x,
                                    "y": y, "orient_idx": orient,
                                    "entry": solver.Value(ent[bid]),
                                    "exit": solver.Value(ex[bid])}
                changed += _place_key(assignments[bid]) != _place_key(core_a[bid])
                break
    solution = {"operations": core._build_operations(assignments)}
    checked = check_feasibility(prob, solution)
    print(f"solver={solver.StatusName(status)} model={solver.Value(expr):,} "
          f"checker={checked['feasible']} stage={checked['stage']} changed={changed}", flush=True)
    if checked["feasible"]:
        json.dump(solution, open(OUTPUT_PATH, "w", encoding="utf-8"), separators=(",", ":"))
        print(f"FINAL objective={checked['objective']:,.0f} Z1={checked['obj1']:.0f} "
              f"Z2={checked['obj2']:.0f} Z3={checked['obj3']:.0f}", flush=True)
    else:
        print("violations:", *checked["violations"][:5], sep="\n  ", flush=True)


if __name__ == "__main__":
    main()
