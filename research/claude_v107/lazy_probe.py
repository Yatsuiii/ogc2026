"""Memory-safe rerun of the unfinished lazy global CP-SAT axis (07-17, OOM-killed,
explicitly not closed) against v107 incumbents, per the log's own prescription:
unbuffered output, fewer workers, conservative widening, plus an RSS abort guard
and per-round best-bound reporting.

Purpose (tier-2 calibration): the interim report proves ~2-3x better solutions
exist on the P3-P6 classes. This probe asks whether a candidate-rich exact model
finds structure below our basin on a small P3-class instance (prob_25) and a
dense P5/P6-class one (prob_27), and what the model's bound says about headroom
within the candidate set (NOT a valid global bound -- candidates restrict, cuts
relax; reported with that caveat).

Usage: PYTHONHASHSEED=0 python3 -u lazy_probe.py prob_25 <hint_sol.json> [total_s] [round_s]
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v107_work")
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import cpsat_repair as CR  # noqa: E402
import full_cpsat as FC  # noqa: E402
import _v95_core as S  # noqa: E402
import rich_cpsat as RC  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402

CANDS_PER_BAY = 8
GRID_CAP = 3
CONTACT_CAP = 3
WIDEN_STEP = 4
WORKERS = 2
RSS_ABORT_KB = 8 * 1024 * 1024
VIOLATION_RE = re.compile(r"block (\d+)")


def _rss_kb() -> int:
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith("VmRSS"):
                return int(line.split()[1])
    return 0


def _fitting_orients(blocks_data, bid, bay):
    bd = blocks_data[bid]
    out = []
    for oi in range(len(bd["shape"])):
        bb = bg._block_bbox(bd, oi)
        if bb[2] - bb[0] <= bay.width + 1e-6 and bb[3] - bb[1] <= bay.height + 1e-6:
            out.append(oi)
    return out


def build_candidates(prob, bays, hint_assignments, extra_cap):
    blocks_data = prob["blocks"]
    n, nb = len(blocks_data), len(bays)
    cand = {b: {j: [] for j in range(nb)} for b in range(n)}
    for b in range(n):
        bd = blocks_data[b]
        cap = CANDS_PER_BAY + extra_cap.get(b, 0)
        hint = hint_assignments.get(b)
        for j in range(nb):
            bay = bays[j]
            seen = set()
            slot = cand[b][j]
            if hint is not None and hint["bay_id"] == j:
                key = (int(hint["x"]), int(hint["y"]), hint["orient_idx"])
                if bay.contains_block(Block(block_id=b, block_data=bd, x=key[0],
                                            y=key[1], orient_idx=key[2])):
                    slot.append(key)
                    seen.add(key)
            for oi in _fitting_orients(blocks_data, b, bay):
                bb = bg._block_bbox(bd, oi)
                for x, y in bg._candidate_positions(bay.width, bay.height, [],
                                                    bb)[:CONTACT_CAP]:
                    key = (x, y, oi)
                    if key not in seen and len(slot) < cap:
                        seen.add(key)
                        slot.append(key)
            for x, y, oi2 in RC._grid_positions(bd, bay, cap=GRID_CAP, pitch=1):
                key = (x, y, oi2)
                if key not in seen and len(slot) < cap:
                    seen.add(key)
                    slot.append(key)
    return cand


def _add_objective_with_bound(model, prob_info, blocks_data, cand, pick, ent, ex,
                              n, nb, horizon, bound):
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]
    tard = []
    for b in range(n):
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - blocks_data[b]["due_date"], 0])
        tard.append(t)
    wl = [blocks_data[b]["workload"] for b in range(n)]
    bay_w = [d.get("weight", 1.0) for d in prob_info["bays"]]
    max_load = int(sum(wl)) + 1
    load = []
    for j in range(nb):
        lv = model.NewIntVar(0, max_load, f"load_{j}")
        model.Add(lv == sum(int(wl[b]) * pick[b, j, ci]
                            for b in range(n) for ci in range(len(cand[b][j]))))
        load.append(lv)
    z2_scaled = model.NewIntVar(0, max_load * 1000, "z2s")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                model.Add(z2_scaled >= int(bay_w[j1] * 100) * load[j1]
                          - int(bay_w[j2] * 100) * load[j2])
    z2 = model.NewIntVar(0, max_load * 10, "z2")
    model.AddDivisionEquality(z2, z2_scaled, 100)
    pref = [blocks_data[b]["bay_preferences"] for b in range(n)]
    smax = [max(p) for p in pref]
    z3_terms = [pick[b, j, ci] * (smax[b] - pref[b][j])
                for b in range(n) for j in range(nb)
                for ci in range(len(cand[b][j]))]
    obj = int(w1) * sum(tard) + int(w2) * z2 + int(w3) * sum(z3_terms)
    model.Minimize(obj)
    if bound is not None:
        model.Add(obj <= int(bound) - 1)


def build_model(prob, bays, cand, cuts, hint_assignments, bound, horizon):
    blocks_data = prob["blocks"]
    n, nb = len(blocks_data), len(bays)
    model = cp_model.CpModel()
    cmp = CR._Cmp(model)
    pick, ent, ex = FC._add_vars(model, blocks_data, cand, n, nb, horizon)
    for b, c in cuts:
        for j in range(nb):
            if cand[b][j] and cand[c][j]:
                cond = CR._pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
                FC._add_pair(model, blocks_data, bays[j], cand, pick, cond, b, c, j)
    _add_objective_with_bound(model, prob, blocks_data, cand, pick, ent, ex, n,
                              nb, horizon, bound)
    for b, a in hint_assignments.items():
        j = a["bay_id"]
        key = (int(a["x"]), int(a["y"]), a["orient_idx"])
        for ci, c in enumerate(cand[b][j]):
            if c == key:
                model.AddHint(pick[b, j, ci], 1)
                break
        model.AddHint(ent[b], int(a["entry"]))
        model.AddHint(ex[b], int(a["exit"]))
    return model, pick, ent, ex


def extract_violations(violations):
    pairs, singles = set(), set()
    for v in violations:
        ids = sorted({int(m) for m in VIOLATION_RE.findall(v)})
        if len(ids) == 2:
            pairs.add((ids[0], ids[1]))
        elif len(ids) == 1:
            singles.add(ids[0])
    return pairs, singles


def run_round(prob, bays, instance, round_i, cuts, extra_cap, best_obj, best_sol,
              hint_assignments, horizon, deadline, round_budget):
    cand = build_candidates(prob, bays, hint_assignments, extra_cap)
    n_cand = sum(len(cand[b][j]) for b in cand for j in cand[b])
    bound = best_obj if round_i > 1 else None
    model, pick, ent, ex = build_model(prob, bays, cand, cuts, hint_assignments,
                                       bound, horizon)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(round_budget,
                                                deadline - time.monotonic())
    solver.parameters.num_search_workers = WORKERS
    t0 = time.monotonic()
    status = solver.Solve(model)
    dt = time.monotonic() - t0
    tag = solver.StatusName(status)
    try:
        bb = solver.BestObjectiveBound()
    except Exception:  # noqa: BLE001
        bb = float("nan")
    print(f"round {round_i}: {tag} ({dt:.1f}s) cands={n_cand} cuts={len(cuts)} "
          f"model_bound={bb:,.0f} rss={_rss_kb() / 1e6:.1f}GB", flush=True)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return best_obj, best_sol, True
    assignments = FC._extract(solver, pick, cand, len(prob["blocks"]), len(bays),
                              ent, ex)
    cand_sol = {"operations": S._build_operations(assignments)}
    rc = check_feasibility(prob, cand_sol)
    if rc["feasible"]:
        improved = rc["objective"] < best_obj - 1e-6
        print(f"  CHECKER FEASIBLE obj={rc['objective']:,.0f} "
              f"(best {best_obj:,.0f}) improved={improved}", flush=True)
        if improved:
            best_obj = rc["objective"]
            best_sol = cand_sol
            out = os.path.join(ROOT, "research/claude_v107",
                               f"lazy_{instance}_best.json")
            with open(out, "w") as fh:
                json.dump(best_sol, fh, separators=(",", ":"))
        return best_obj, best_sol, False
    pairs, singles = extract_violations(rc["violations"])
    new_pairs = pairs - cuts
    cuts |= new_pairs
    for b, c in new_pairs:
        extra_cap[b] = extra_cap.get(b, 0) + WIDEN_STEP
        extra_cap[c] = extra_cap.get(c, 0) + WIDEN_STEP
    for b in singles:
        extra_cap[b] = extra_cap.get(b, 0) + WIDEN_STEP
    print(f"  CHECKER INFEASIBLE stage={rc['stage']} new_cuts={len(new_pairs)} "
          f"singles={len(singles)} total_cuts={len(cuts)}", flush=True)
    if not new_pairs and not singles:
        return best_obj, best_sol, True
    return best_obj, best_sol, False


def main() -> None:
    instance = sys.argv[1]
    hint_path = sys.argv[2]
    total_budget = float(sys.argv[3]) if len(sys.argv) > 3 else 900.0
    round_budget = float(sys.argv[4]) if len(sys.argv) > 4 else 90.0
    idx = int(instance.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    prob = json.load(open(os.path.join(ROOT, inst_dir, f"{instance}.json")))
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    hint_sol = json.load(open(hint_path))
    hint_rc = check_feasibility(prob, hint_sol)
    if not hint_rc["feasible"]:
        raise SystemExit(f"hint infeasible at stage {hint_rc['stage']}")
    hint_assignments, _, _, _ = S._parse_solution(prob, hint_sol)
    horizon = max(a["exit"] for a in hint_assignments.values()) + 5
    print(f"{instance}: hint objective {hint_rc['objective']:,.0f} "
          f"horizon={horizon} n={len(prob['blocks'])} bays={len(bays)}",
          flush=True)
    cuts: set = set()
    extra_cap: dict = {}
    best_obj, best_sol = hint_rc["objective"], hint_sol
    deadline = time.monotonic() + total_budget
    for round_i in range(1, 41):
        if time.monotonic() >= deadline:
            print("out of budget", flush=True)
            break
        if _rss_kb() > RSS_ABORT_KB:
            print("RSS guard tripped -- aborting cleanly", flush=True)
            break
        best_obj, best_sol, stop = run_round(
            prob, bays, instance, round_i, cuts, extra_cap, best_obj, best_sol,
            hint_assignments, horizon, deadline, round_budget)
        if stop:
            break
    print(f"FINAL {instance}: best {best_obj:,.0f} vs hint "
          f"{hint_rc['objective']:,.0f} "
          f"({(best_obj / hint_rc['objective'] - 1) * 100:+.2f}%)", flush=True)


if __name__ == "__main__":
    main()
