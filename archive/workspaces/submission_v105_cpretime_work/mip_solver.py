from __future__ import annotations

import contextlib
import io
import math
import os
import time

import baseline_greedy as bg
from utils import Bay, Block, check_feasibility

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LICENSE = "/home/Yatsuiii/Documents/xpauth(9.9).xpr"
_XP_INITIALIZED = False


def _xp():
    global _XP_INITIALIZED
    import xpress as xp

    if not _XP_INITIALIZED:
        license_path = os.environ.get("OGC_XPRESS_LICENSE", DEFAULT_LICENSE)
        if not os.path.exists(license_path):
            raise FileNotFoundError(
                f"full Xpress license not found: {license_path}; set OGC_XPRESS_LICENSE"
            )
        xp.init(license_path)
        _XP_INITIALIZED = True
    return xp


def _bay_weights(bays_data: list[dict]) -> list[float]:
    avg_area = sum(d["width"] * d["height"] for d in bays_data) / len(bays_data)
    return [avg_area / (d["width"] * d["height"]) for d in bays_data]


def _build_operations(assignments: dict[int, dict]) -> dict:
    return bg._build_operations(list(assignments.values()))


def _solution_from_assignments(assignments) -> dict:
    if isinstance(assignments, dict) and "operations" in assignments:
        return assignments
    if assignments is None:
        return {"operations": {}}
    return {"operations": _build_operations(assignments)}


def _trivial_feasible(prob_info: dict) -> dict:
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    assignments: dict[int, dict] = {}
    cursor = 0
    order = sorted(range(len(blocks_data)),
                   key=lambda i: blocks_data[i]["release_time"])
    for bid in order:
        bd = blocks_data[bid]
        placed = None
        for j, bay in enumerate(bays):
            for oi in range(len(bd["shape"])):
                lx, ly, hx, hy = bg._block_bbox(bd, oi)
                x = math.ceil(-lx - 1e-9)
                y = math.ceil(-ly - 1e-9)
                if x + hx <= bay.width + 1e-9 and y + hy <= bay.height + 1e-9:
                    placed = (j, oi, int(x), int(y))
                    break
            if placed:
                break
        if placed is None:
            placed = (0, 0, 0, 0)
        j, oi, x, y = placed
        entry = max(int(bd["release_time"]), cursor)
        exit_t = entry + max(int(bd["processing_time"]), 1)
        cursor = exit_t
        assignments[bid] = {
            "block_id": bid,
            "bay_id": j,
            "x": x,
            "y": y,
            "orient_idx": oi,
            "entry_time": entry,
            "exit_time": exit_t,
        }
    return {"operations": _build_operations(assignments)}


def _orientation_boxes(blk: dict) -> list[tuple[int, int, int]]:
    seen: set[tuple[int, int]] = set()
    out: list[tuple[int, int, int]] = []
    for oi in range(len(blk["shape"])):
        bb = bg._block_bbox(blk, oi)
        wh = (int(math.ceil(bb[2] - bb[0])), int(math.ceil(bb[3] - bb[1])))
        if wh not in seen:
            seen.add(wh)
            out.append((oi, wh[0], wh[1]))
    return out


def _fit_orientations(blk: dict, bay: Bay) -> list[tuple[int, int, int]]:
    out = []
    for oi, w, h in _orientation_boxes(blk):
        if w <= bay.width + 1e-6 and h <= bay.height + 1e-6:
            out.append((oi, w, h))
    return out


def _best_in_bay(bid: int, blk_data: dict, bay: Bay, bay_id: int,
                 placed: list[Block], schedule: list[tuple[int, int]],
                 loads: list[float], bay_weights: list[float],
                 w1: float, w2: float, w3: float) -> tuple[int, int, int, int, int] | None:
    r_time = blk_data["release_time"]
    proc = blk_data["processing_time"]
    due = blk_data["due_date"]
    workload = blk_data["workload"]
    prefs = blk_data["bay_preferences"]
    s_max = max(prefs)
    best = None
    best_score = float("inf")
    for oi, _, _ in _fit_orientations(blk_data, bay):
        bb = bg._block_bbox(blk_data, oi)
        candidates = bg._candidate_positions(bay.width, bay.height, placed, bb)
        for cx, cy in candidates:
            nb = Block(block_id=bid, block_data=blk_data, x=cx, y=cy, orient_idx=oi)
            entry, exit_t = bg._find_earliest_slot(nb, bay, placed, schedule, r_time, proc)
            if entry is None:
                continue
            tard = max(0.0, exit_t - due)
            score = bg._placement_score(
                tard, workload, loads, bay_id, s_max - prefs[bay_id], bay_weights,
                w1, w2, w3, top_y=cy + bb[3]
            )
            if score < best_score:
                best_score = score
                best = (bay_id, cx, cy, oi, entry, exit_t)
    return best


def _realize_seed(prob_info: dict, bay_of: dict[int, int], order: list[int],
                  budget: float) -> dict | None:
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    blocks_data = prob_info["blocks"]
    bay_weights = _bay_weights(prob_info["bays"])
    w1, w2, w3 = (prob_info["weights"][k] for k in ("w1", "w2", "w3"))
    n_bays = len(bays)
    bay_placed: list[list[Block]] = [[] for _ in range(n_bays)]
    bay_schedule: list[list[tuple[int, int]]] = [[] for _ in range(n_bays)]
    bay_loads = [0.0] * n_bays
    assignments: dict[int, dict] = {}
    deadline = time.monotonic() + budget
    for bid in order:
        if time.monotonic() >= deadline:
            return None
        blk = blocks_data[bid]
        chosen = bay_of.get(bid)
        cand = None
        if chosen is not None:
            cand = _best_in_bay(
                bid, blk, bays[chosen], chosen, bay_placed[chosen], bay_schedule[chosen],
                bay_loads, bay_weights, w1, w2, w3
            )
        if cand is None:
            for j, bay in enumerate(bays):
                cand = _best_in_bay(
                    bid, blk, bay, j, bay_placed[j], bay_schedule[j],
                    bay_loads, bay_weights, w1, w2, w3
                )
                if cand is not None:
                    break
        if cand is None:
            bay_id, px, py, oi, entry, exit_t = bg._force_place(
                bid, blocks_data, bays, bay_schedule, blk["bay_preferences"]
            )
        else:
            bay_id, px, py, oi, entry, exit_t = cand
        blk_obj = Block(block_id=bid, block_data=blk, x=int(px), y=int(py), orient_idx=oi)
        bay_placed[bay_id].append(blk_obj)
        bay_schedule[bay_id].append((int(entry), int(exit_t)))
        bay_loads[bay_id] += blk["workload"]
        assignments[bid] = {
            "block_id": bid,
            "bay_id": bay_id,
            "x": int(px),
            "y": int(py),
            "orient_idx": oi,
            "entry_time": int(entry),
            "exit_time": int(exit_t),
        }
    sol = {"operations": _build_operations(assignments)}
    return sol if check_feasibility(prob_info, sol)["feasible"] else None


def _solve_two_stage(prob_info: dict, time_limit: float, warm_assign: dict[int, int] | None = None):
    xp = _xp()
    blocks = prob_info["blocks"]
    bays = prob_info["bays"]
    n_blk, n_bays = len(blocks), len(bays)
    tl = max(1.0, time_limit)
    p = xp.problem()
    p.setControl("outputlog", 0)
    p.setControl("maxtime", -int(math.ceil(tl)))
    p.setControl("miprelstop", 0.02)
    x = {(i, j): p.addVariable(vartype=xp.binary) for i in range(n_blk) for j in range(n_bays)}
    e = [p.addVariable(lb=blocks[i]["release_time"]) for i in range(n_blk)]
    tard = [p.addVariable(lb=0.0) for _ in range(n_blk)]
    load = [p.addVariable(lb=0.0) for _ in range(n_bays)]
    zhi = p.addVariable(lb=0.0)
    zlo = p.addVariable(lb=0.0)
    prefs = [b["bay_preferences"] for b in blocks]
    smax = [max(p) for p in prefs]

    for i in range(n_blk):
        p.addConstraint(xp.Sum(x[i, j] for j in range(n_bays)) == 1)
        p.addConstraint(tard[i] >= e[i] + blocks[i]["processing_time"] - blocks[i]["due_date"])
    for j in range(n_bays):
        p.addConstraint(load[j] == xp.Sum(x[i, j] * blocks[i]["workload"] for i in range(n_blk)))
        p.addConstraint(zhi >= _bay_weights(bays)[j] * load[j])
        p.addConstraint(zlo <= _bay_weights(bays)[j] * load[j])
    if warm_assign:
        vars_, vals = [], []
        for i, bj in warm_assign.items():
            for j in range(n_bays):
                vars_.append(x[i, j])
                vals.append(1.0 if j == bj else 0.0)
        p.addMipSol(vals, vars_, name="warm_two_stage")

    obj = (
        xp.Sum(tard[i] for i in range(n_blk))
        + 0.01 * (zhi - zlo)
        + xp.Sum(x[i, j] * (smax[i] - prefs[i][j]) for i in range(n_blk) for j in range(n_bays))
    )
    p.setObjective(obj, sense=xp.minimize)
    started = time.monotonic()
    p.mipOptimize()
    seconds = time.monotonic() - started
    if p.attributes.mipsols == 0:
        return None
    bay_of = {i: max(range(n_bays), key=lambda j: float(p.getSolution(x[i, j]))) for i in range(n_blk)}
    order = sorted(range(n_blk), key=lambda i: float(p.getSolution(e[i])))
    return {"bay_of": bay_of, "order": order, "seconds": seconds, "objective": float(p.attributes.mipobjval)}


def _solve_full_seed(prob_info: dict, time_limit: float, warm_seed: dict | None = None):
    xp = _xp()
    blocks = prob_info["blocks"]
    bays = prob_info["bays"]
    n_blk, n_bays = len(blocks), len(bays)
    bay_w = [b["width"] for b in bays]
    bay_h = [b["height"] for b in bays]
    tl = max(1.0, time_limit)
    p = xp.problem()
    p.setControl("outputlog", 0)
    p.setControl("maxtime", -int(math.ceil(tl)))
    p.setControl("miprelstop", 0.02)
    x = {(i, j): p.addVariable(vartype=xp.binary) for i in range(n_blk) for j in range(n_bays)}
    o = {}
    widths = {}
    heights = {}
    for i, blk in enumerate(blocks):
        opts = _orientation_boxes(blk)
        for r, w, h in opts:
            o[i, r] = p.addVariable(vartype=xp.binary)
            widths[i, r] = w
            heights[i, r] = h
        p.addConstraint(xp.Sum(o[i, r] for r, _, _ in opts) == 1)
    e = [p.addVariable(lb=blocks[i]["release_time"]) for i in range(n_blk)]
    px = [p.addVariable(lb=0.0, ub=max(bay_w)) for _ in range(n_blk)]
    py = [p.addVariable(lb=0.0, ub=max(bay_h)) for _ in range(n_blk)]
    tard = [p.addVariable(lb=0.0) for _ in range(n_blk)]
    load = [p.addVariable(lb=0.0) for _ in range(n_bays)]
    zhi = p.addVariable(lb=0.0)
    zlo = p.addVariable(lb=0.0)
    prefs = [b["bay_preferences"] for b in blocks]
    smax = [max(pf) for pf in prefs]
    bay_weights = _bay_weights(bays)
    M = max(max(b["width"] for b in bays), max(b["height"] for b in bays)) + max(
        max(b["due_date"] for b in blocks), max(b["processing_time"] for b in blocks)
    ) + 10

    for i in range(n_blk):
        p.addConstraint(xp.Sum(x[i, j] for j in range(n_bays)) == 1)
        p.addConstraint(tard[i] >= e[i] + blocks[i]["processing_time"] - blocks[i]["due_date"])
        for j in range(n_bays):
            p.addConstraint(px[i] + xp.Sum(o[i, r] * widths[i, r] for r, _, _ in _orientation_boxes(blocks[i])) <= bay_w[j] + M * (1 - x[i, j]))
            p.addConstraint(py[i] + xp.Sum(o[i, r] * heights[i, r] for r, _, _ in _orientation_boxes(blocks[i])) <= bay_h[j] + M * (1 - x[i, j]))
    for j in range(n_bays):
        p.addConstraint(load[j] == xp.Sum(x[i, j] * blocks[i]["workload"] for i in range(n_blk)))
        p.addConstraint(zhi >= bay_weights[j] * load[j])
        p.addConstraint(zlo <= bay_weights[j] * load[j])

    for i in range(n_blk):
        for k in range(i + 1, n_blk):
            for j in range(n_bays):
                same = p.addVariable(vartype=xp.binary)
                p.addConstraint(same <= x[i, j])
                p.addConstraint(same <= x[k, j])
                p.addConstraint(same >= x[i, j] + x[k, j] - 1)
                d1 = p.addVariable(vartype=xp.binary)
                d2 = p.addVariable(vartype=xp.binary)
                d3 = p.addVariable(vartype=xp.binary)
                d4 = p.addVariable(vartype=xp.binary)
                d5 = p.addVariable(vartype=xp.binary)
                d6 = p.addVariable(vartype=xp.binary)
                for d in (d1, d2, d3, d4, d5, d6):
                    p.addConstraint(d <= same)
                p.addConstraint(d1 + d2 + d3 + d4 + d5 + d6 >= same)
                wi = xp.Sum(o[i, r] * widths[i, r] for r, _, _ in _orientation_boxes(blocks[i]))
                hi = xp.Sum(o[i, r] * heights[i, r] for r, _, _ in _orientation_boxes(blocks[i]))
                wk = xp.Sum(o[k, r] * widths[k, r] for r, _, _ in _orientation_boxes(blocks[k]))
                hk = xp.Sum(o[k, r] * heights[k, r] for r, _, _ in _orientation_boxes(blocks[k]))
                p.addConstraint(e[i] + blocks[i]["processing_time"] <= e[k] + M * (1 - d1))
                p.addConstraint(e[k] + blocks[k]["processing_time"] <= e[i] + M * (1 - d2))
                p.addConstraint(px[i] + wi <= px[k] + M * (1 - d3))
                p.addConstraint(px[k] + wk <= px[i] + M * (1 - d4))
                p.addConstraint(py[i] + hi <= py[k] + M * (1 - d5))
                p.addConstraint(py[k] + hk <= py[i] + M * (1 - d6))

    if warm_seed:
        vars_, vals = [], []
        for i, bj in warm_seed.get("bay_of", {}).items():
            for j in range(n_bays):
                vars_.append(x[i, j])
                vals.append(1.0 if j == bj else 0.0)
        for i, oi in warm_seed.get("orient_of", {}).items():
            for r, _, _ in _orientation_boxes(blocks[i]):
                vars_.append(o[i, r])
                vals.append(1.0 if r == oi else 0.0)
        for i, t in warm_seed.get("entry", {}).items():
            vars_.append(e[i]); vals.append(float(t))
        p.addMipSol(vals, vars_, name="warm_full")

    obj = (
        xp.Sum(tard[i] for i in range(n_blk))
        + 0.01 * (zhi - zlo)
        + xp.Sum(x[i, j] * (smax[i] - prefs[i][j]) for i in range(n_blk) for j in range(n_bays))
    )
    p.setObjective(obj, sense=xp.minimize)
    started = time.monotonic()
    p.mipOptimize()
    seconds = time.monotonic() - started
    if p.attributes.mipsols == 0:
        return None
    bay_of = {i: max(range(n_bays), key=lambda j: float(p.getSolution(x[i, j]))) for i in range(n_blk)}
    orient_of = {}
    entry = {}
    for i, blk in enumerate(blocks):
        opts = _orientation_boxes(blk)
        orient_of[i] = max((r for r, _, _ in opts), key=lambda r: float(p.getSolution(o[i, r])))
        entry[i] = int(round(float(p.getSolution(e[i]))))
    order = sorted(range(n_blk), key=lambda i: entry[i])
    return {"bay_of": bay_of, "orient_of": orient_of, "entry": entry, "order": order,
            "seconds": seconds, "objective": float(p.attributes.mipobjval)}


def _merge_feasible(best, cand):
    if cand is None:
        return best
    if best is None:
        return cand
    return cand if cand["objective"] < best["objective"] - 1e-6 else best


def algorithm(prob_info: dict, timelimit: float) -> dict:
    t0 = time.monotonic()
    fallback = _trivial_feasible(prob_info)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            greedy = _solution_from_assignments(
                bg.greedyalgorithm(prob_info, min(8.0, max(2.0, 0.15 * timelimit)))
            )
        if check_feasibility(prob_info, greedy).get("feasible"):
            fallback = greedy
    except Exception:
        pass
    best = check_feasibility(prob_info, fallback)
    best_sol = fallback
    best_obj = best["objective"] if best.get("feasible") else float("inf")

    stage1_t = max(5.0, 0.25 * timelimit)
    stage1 = None
    try:
        warm = None
        stage1 = _solve_two_stage(prob_info, min(stage1_t, timelimit - 2.0), warm_assign=warm)
    except Exception as e:
        stage1 = None
    if stage1 is not None:
        seed = _realize_seed(prob_info, stage1["bay_of"], stage1["order"], min(0.25 * timelimit, 30.0))
        if seed is not None:
            rc = check_feasibility(prob_info, seed)
            if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
                best_sol, best_obj, best = seed, rc["objective"], rc

    remain = max(1.0, timelimit - (time.monotonic() - t0) - 2.0)
    if len(prob_info["blocks"]) <= 120 and remain > 5.0:
        try:
            full = _solve_full_seed(prob_info, min(remain, 0.15 * timelimit, 12.0),
                                    warm_seed=stage1)
        except Exception:
            full = None
        if full is not None:
            seed = _realize_seed(prob_info, full["bay_of"], full["order"], min(0.25 * timelimit, 30.0))
            if seed is not None:
                rc = check_feasibility(prob_info, seed)
                if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
                    best_sol, best_obj, best = seed, rc["objective"], rc

    return best_sol
