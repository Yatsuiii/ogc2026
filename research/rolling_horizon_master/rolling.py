"""From-empty exact rolling-horizon placement and scheduling constructor.

Usage: rolling.py SUB_DIR INSTANCE BUDGET OUTPUT

Blocks are committed in EDD batches.  Every batch jointly chooses bay, orientation,
position, entry, and exit under the authoritative pairwise Stage-5 geometry rules.
Committed blocks remain fixed, making each model small while preserving global history.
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
WINDOW = int(os.environ.get("RHM_WINDOW", "24"))
COMMIT = int(os.environ.get("RHM_COMMIT", "8"))
CAND_BAY = int(os.environ.get("RHM_CAND_BAY", "6"))
SLICE = float(os.environ.get("RHM_SLICE", "7"))
WORKERS = int(os.environ.get("RHM_WORKERS", "4"))


def _static_positions(bay: Bay, bbox: tuple[float, float, float, float]):
    x0, y0, x1, y1 = bbox
    xmin, ymin = math.ceil(-x0), math.ceil(-y0)
    xmax, ymax = math.floor(bay.width - x1), math.floor(bay.height - y1)
    if xmin > xmax or ymin > ymax:
        return []
    xs = sorted({xmin, xmax, (xmin + xmax) // 2})
    ys = sorted({ymin, ymax, (ymin + ymax) // 2})
    return [(x, y) for x in xs for y in ys]


def _candidate_sets(prob, bays, fixed, batch):
    blocks = prob["blocks"]
    placed = [[] for _ in bays]
    aabbs = [[] for _ in bays]
    for bid, assignment in fixed.items():
        block = cr._blk(blocks, bid, assignment["x"], assignment["y"],
                        assignment["orient_idx"])
        placed[assignment["bay_id"]].append(block)
        aabbs[assignment["bay_id"]].append(block.bounding_rect())

    candidates = {}
    for bid in batch:
        options = []
        for bay_id, bay in enumerate(bays):
            bay_options = []
            orientations = len(blocks[bid]["shape"])
            per_orient = max(1, CAND_BAY // orientations)
            for orient in range(orientations):
                bbox = bg._block_bbox(blocks[bid], orient)
                positions = core._gen_candidates(
                    bay, placed[bay_id], aabbs[bay_id], bbox
                )
                positions += _static_positions(bay, bbox)
                added = 0
                for x, y in positions:
                    key = (bay_id, int(x), int(y), orient)
                    if (key not in bay_options
                            and bay.contains_block(cr._blk(blocks, bid, x, y, orient))):
                        bay_options.append(key)
                        added += 1
                    if added >= per_orient:
                        break
            options.extend(bay_options)
        candidates[bid] = options
        if not options:
            return None
    return candidates


def _vars(model, blocks, candidates, batch, horizon):
    pick, ent, ex = {}, {}, {}
    for bid in batch:
        for ci in range(len(candidates[bid])):
            pick[bid, ci] = model.NewBoolVar(f"p_{bid}_{ci}")
        model.AddExactlyOne(pick[bid, ci] for ci in range(len(candidates[bid])))
        release = int(blocks[bid]["release_time"])
        proc = int(blocks[bid]["processing_time"])
        ent[bid] = model.NewIntVar(release, horizon - proc, f"e_{bid}")
        ex[bid] = model.NewIntVar(release + proc, horizon, f"x_{bid}")
        model.Add(ex[bid] == ent[bid] + proc)
    return pick, ent, ex


def _batch_pair(model, cmp, blocks, bays, candidates, pick, ent, ex, left, right):
    active = []
    for li, (bay_id, x1, y1, o1) in enumerate(candidates[left]):
        first = cr._blk(blocks, left, x1, y1, o1)
        for ri, (other_bay, x2, y2, o2) in enumerate(candidates[right]):
            if bay_id != other_bay:
                continue
            flags = cr._geo_flags(
                bays[bay_id], first, cr._blk(blocks, right, x2, y2, o2)
            )
            if any(flags):
                active.append((li, ri, flags))
    if not active:
        return
    cond = cr._pair_conds(cmp, ent[left], ex[left], left,
                          ent[right], ex[right], right)
    for li, ri, flags in active:
        for flag, key in zip(flags, cr._KEYS):
            if flag:
                cr._gate(model, [pick[left, li], pick[right, ri]], cond[key])


def _fixed_pair(model, cmp, blocks, bays, candidates, pick, ent, ex,
                bid, other, assignment):
    fixed_block = cr._blk(blocks, other, assignment["x"], assignment["y"],
                          assignment["orient_idx"])
    active = []
    for ci, (bay_id, x, y, orient) in enumerate(candidates[bid]):
        if bay_id != assignment["bay_id"]:
            continue
        flags = cr._geo_flags(
            bays[bay_id], cr._blk(blocks, bid, x, y, orient), fixed_block
        )
        if any(flags):
            active.append((ci, flags))
    if not active:
        return
    cond = cr._pair_conds(cmp, ent[bid], ex[bid], bid,
                          int(assignment["entry"]), int(assignment["exit"]), other)
    for ci, flags in active:
        for flag, key in zip(flags, cr._KEYS):
            if flag:
                cr._gate(model, [pick[bid, ci]], cond[key])


def _objective(model, prob, candidates, batch, fixed, pick, ent, ex):
    blocks, bays = prob["blocks"], prob["bays"]
    tard = []
    for bid in batch:
        value = model.NewIntVar(0, 10000, f"t_{bid}")
        model.AddMaxEquality(value, [ex[bid] - int(blocks[bid]["due_date"]), 0])
        tard.append(value)

    total = sum(int(block["workload"]) for block in blocks)
    fixed_load = [0] * len(bays)
    for bid, assignment in fixed.items():
        fixed_load[assignment["bay_id"]] += int(blocks[bid]["workload"])
    loads = []
    for bay_id in range(len(bays)):
        value = model.NewIntVar(0, total, f"load_{bay_id}")
        terms = [int(blocks[bid]["workload"]) * pick[bid, ci]
                 for bid in batch for ci, option in enumerate(candidates[bid])
                 if option[0] == bay_id]
        model.Add(value == fixed_load[bay_id] + sum(terms))
        loads.append(value)
    areas = [bay["width"] * bay["height"] for bay in bays]
    average = sum(areas) / len(areas)
    factors = [round(1000 * average / area) for area in areas]
    z2s = model.NewIntVar(0, total * max(factors), "z2s")
    for left in range(len(bays)):
        for right in range(left + 1, len(bays)):
            model.Add(z2s >= factors[left] * loads[left] - factors[right] * loads[right])
            model.Add(z2s >= factors[right] * loads[right] - factors[left] * loads[left])
    z2 = model.NewIntVar(0, total * 2, "z2")
    model.AddDivisionEquality(z2, z2s, 1000)

    pref = []
    for bid in batch:
        prefs = blocks[bid]["bay_preferences"]
        best = max(prefs)
        pref.extend(int(best - prefs[option[0]]) * pick[bid, ci]
                    for ci, option in enumerate(candidates[bid]))
    weights = prob["weights"]
    primary = (int(weights["w1"]) * sum(tard)
               + int(weights["w2"]) * z2
               + int(weights["w3"]) * sum(pref))
    model.Minimize(primary * 1000 + sum(ent.values()))


def _solve_batch(prob, bays, fixed, batch, deadline):
    candidates = _candidate_sets(prob, bays, fixed, batch)
    if candidates is None:
        return None, 0
    blocks = prob["blocks"]
    horizon = max(max((a["exit"] for a in fixed.values()), default=0),
                  max(block["due_date"] for block in blocks)) + sum(
                      block["processing_time"] for block in blocks)
    model = cp_model.CpModel()
    cmp = cr._Cmp(model)
    pick, ent, ex = _vars(model, blocks, candidates, batch, horizon)
    for index, bid in enumerate(batch):
        for other in batch[index + 1:]:
            _batch_pair(model, cmp, blocks, bays, candidates, pick, ent, ex, bid, other)
        for other, assignment in fixed.items():
            _fixed_pair(model, cmp, blocks, bays, candidates, pick, ent, ex,
                        bid, other, assignment)
    _objective(model, prob, candidates, batch, fixed, pick, ent, ex)
    remaining = deadline - time.monotonic()
    if remaining < 0.2:
        return None, sum(map(len, candidates.values()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.1, min(SLICE, remaining))
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 20260719 + len(fixed)
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, sum(map(len, candidates.values()))
    result = {}
    for bid in batch:
        for ci, (bay_id, x, y, orient) in enumerate(candidates[bid]):
            if solver.Value(pick[bid, ci]):
                result[bid] = {"block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                               "orient_idx": orient, "entry": solver.Value(ent[bid]),
                               "exit": solver.Value(ex[bid])}
                break
    return result, sum(map(len, candidates.values()))


def _fallback(prob, bays, fixed, batch):
    clock = max((a["exit"] for a in fixed.values()), default=0) + 1
    result = {}
    for bid in batch:
        option = None
        for bay_id, bay in enumerate(bays):
            for orient in range(len(prob["blocks"][bid]["shape"])):
                bbox = bg._block_bbox(prob["blocks"][bid], orient)
                positions = _static_positions(bay, bbox)
                if positions:
                    x, y = positions[0]
                    option = bay_id, x, y, orient
                    break
            if option is not None:
                break
        if option is None:
            raise RuntimeError("block does not fit any bay")
        bay_id, x, y, orient = option
        entry = max(clock, int(prob["blocks"][bid]["release_time"]))
        exit_time = entry + int(prob["blocks"][bid]["processing_time"])
        result[bid] = {"block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                       "orient_idx": orient, "entry": entry, "exit": exit_time}
        clock = exit_time + 1
    return result


def main() -> None:
    prob = json.load(open(INSTANCE_PATH, encoding="utf-8"))
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    order = sorted(range(len(blocks)), key=lambda bid: (
        blocks[bid]["due_date"],
        blocks[bid]["due_date"] - blocks[bid]["release_time"] - blocks[bid]["processing_time"],
        bid,
    ))
    deadline = time.monotonic() + BUDGET
    fixed = {}
    for offset in range(0, len(order), COMMIT):
        window = order[offset:offset + WINDOW]
        commit = window[:COMMIT]
        started = time.monotonic()
        result, columns = _solve_batch(prob, bays, fixed, window, deadline - 1.0)
        source = "cp"
        if result is None:
            result = _fallback(prob, bays, fixed, window)
            source = "fallback"
        fixed.update({bid: result[bid] for bid in commit})
        print(f"window={offset // COMMIT + 1} placed={len(fixed)}/{len(blocks)} "
              f"lookahead={len(window)} cols={columns} source={source} "
              f"sec={time.monotonic() - started:.1f}", flush=True)
    solution = {"operations": core._build_operations(fixed)}
    checked = check_feasibility(prob, solution)
    print(f"FINAL feasible={checked['feasible']} stage={checked['stage']} "
          f"obj={checked.get('objective')} Z1={checked.get('obj1')} "
          f"Z2={checked.get('obj2')} Z3={checked.get('obj3')}", flush=True)
    if checked["feasible"]:
        json.dump(solution, open(OUTPUT_PATH, "w", encoding="utf-8"), separators=(",", ":"))
    else:
        print(*checked["violations"][:10], sep="\n", flush=True)


if __name__ == "__main__":
    main()
