"""Lazy global CP-SAT: solve the WHOLE instance's assignment + position + orientation +
entry/exit + exact Z1/Z2/Z3 objective jointly, without eagerly building every O(n^2*c^2)
pairwise geometry gate up front.

Not the eager rich_cpsat model: that pre-builds every pairwise geometry gate for its whole
candidate set before solving, anchored to incumbent-derived candidates, and is a repair
tool (2026-07-11 P2 testbed finding). Not the geometry-free temporal master either: every
candidate here carries real (x, y, orient) geometry from the start (reusing
cpsat_repair.py's exact `_pair_conds`/`_geo_flags`), so an accepted round IS the final
geometric realization, not a coarse relaxation handed to a separate placer that then failed
Stage 2 five times in a row (2026-07-17 temporal-master closure).

Loop, reusing existing exact machinery throughout:
  - `full_cpsat.py`'s `_add_vars` / `_add_pair` / `_extract` (bay-indexed candidate/pick
    variable structure, and the exact per-pair gate builder).
  - `cpsat_repair.py`'s `_Cmp` / `_pair_conds` / `_geo_flags` (the Stage-5-exact reified
    timing conditions and geometric obstruction facts).
  - `rich_cpsat.py`'s `_grid_positions` (coarse-pitch grid candidate generator).
  - The real, unmodified `check_feasibility` for every round's validation -- this script
    never trusts its own model's notion of feasibility, only the checker's.

Round structure:
  1. Build candidates per (block, bay): the incumbent's own placement (always, in its own
     bay -- v95 stays reproducible), boundary/contact positions, a coarse grid, spread
     across every fitting bay and orientation (covers "preferred-bay alternatives" since
     every fitting bay gets candidates regardless of current assignment).
  2. Rebuild the model from scratch each round: candidates (possibly widened for repeat
     offenders) + every pairwise gate discovered in ANY previous round (not just this one) +
     the exact objective, hinted from the current best-known feasible solution.
  3. Solve for a per-round budget, extract, build operations, run the REAL checker.
  4. Feasible and better than the current best: save immediately, and require the NEXT
     round's objective to strictly improve on it (a hard bound), so the loop keeps hunting
     rather than rediscovering the same point.
  5. Infeasible: regex-extract every offending block PAIR from the violation text (Stage
     2/3/4/5 messages all name the two colliding/obstructing block ids) and add the full
     exact pairwise gate for that pair across every bay both have candidates in -- not a
     `(block, bay)` no-good, a reusable conditional geometry/timing cut, same shape as
     cpsat_repair.py's own window gates. Blocks that keep reoffending across rounds get
     additional candidate columns (a wider grid, more contacts) on the next rebuild.
  6. Repeat up to 20 rounds or 900 seconds; v95 is the fallback and the CP-SAT hint
     throughout.

Usage: lazy_global_cpsat.py [rounds] [budget_s] [round_budget_s]
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.abspath("archive/submissions/submission_v95_dense_split15"))
import baseline_greedy as bg  # noqa: E402
import cpsat_repair as CR  # noqa: E402
import full_cpsat as FC  # noqa: E402
import myalgorithm as S  # noqa: E402
import rich_cpsat as RC  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402

INSTANCE = "prob_26"
HINT_SOL_PATH = "dev/v92/sol_v95_p26_300.json"
REFERENCE_OBJECTIVE = 15_363_672
PROMOTION_THRESHOLD = 14_595_488  # -5%

CANDS_PER_BAY = 10
GRID_CAP = 3
CONTACT_CAP = 3
WIDEN_STEP = 6
VIOLATION_RE = re.compile(r"block (\d+)")


def _fitting_orients(blocks_data, bid, bay):
    bd = blocks_data[bid]
    out = []
    for oi in range(len(bd["shape"])):
        bb = bg._block_bbox(bd, oi)
        if bb[2] - bb[0] <= bay.width + 1e-6 and bb[3] - bb[1] <= bay.height + 1e-6:
            out.append(oi)
    return out


def build_candidates(prob, bays, hint_assignments, extra_cap):
    """cand[b][j] = [(x, y, oi), ...] -- incumbent placement (own bay) always first, then
    boundary contacts and a coarse grid across every fitting bay/orientation. `extra_cap`
    (dict block_id -> int) widens repeatedly-offending blocks' allotment beyond the default."""
    blocks_data = prob["blocks"]
    n, nb = len(blocks_data), len(bays)
    cand: dict[int, dict[int, list[tuple[int, int, int]]]] = {b: {j: [] for j in range(nb)}
                                                              for b in range(n)}
    for b in range(n):
        bd = blocks_data[b]
        cap = CANDS_PER_BAY + extra_cap.get(b, 0)
        hint = hint_assignments.get(b)
        for j in range(nb):
            bay = bays[j]
            seen: set[tuple[int, int, int]] = set()
            slot = cand[b][j]
            if hint is not None and hint["bay_id"] == j:
                key = (int(hint["x"]), int(hint["y"]), hint["orient_idx"])
                if bay.contains_block(Block(block_id=b, block_data=bd, x=key[0], y=key[1],
                                            orient_idx=key[2])):
                    slot.append(key)
                    seen.add(key)
            for oi in _fitting_orients(blocks_data, b, bay):
                bb = bg._block_bbox(bd, oi)
                for x, y in bg._candidate_positions(bay.width, bay.height, [], bb)[:CONTACT_CAP]:
                    key = (x, y, oi)
                    if key not in seen and len(slot) < cap:
                        seen.add(key)
                        slot.append(key)
            # _grid_positions iterates every orientation internally -- called once per bay.
            for x, y, oi2 in RC._grid_positions(bd, bay, cap=GRID_CAP, pitch=1):
                key = (x, y, oi2)
                if key not in seen and len(slot) < cap:
                    seen.add(key)
                    slot.append(key)
    return cand


def _add_objective_with_bound(model, prob_info, blocks_data, cand, pick, ent, ex, n, nb,
                              horizon, bound):
    """Same exact w1*Z1 + w2*Z2 + w3*Z3 as full_cpsat.py's _add_objective, but returns the
    expression too so the caller can force strict improvement on later rounds."""
    w1, w2, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w2"], prob_info["weights"]["w3"]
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
                model.Add(z2_scaled >= int(bay_w[j1] * 100) * load[j1] - int(bay_w[j2] * 100) * load[j2])
    z2 = model.NewIntVar(0, max_load * 10, "z2")
    model.AddDivisionEquality(z2, z2_scaled, 100)

    pref = [blocks_data[b]["bay_preferences"] for b in range(n)]
    smax = [max(p) for p in pref]
    z3_terms = [pick[b, j, ci] * (smax[b] - pref[b][j])
               for b in range(n) for j in range(nb) for ci in range(len(cand[b][j]))]

    obj = int(w1) * sum(tard) + int(w2) * z2 + int(w3) * sum(z3_terms)
    model.Minimize(obj)
    if bound is not None:
        model.Add(obj <= int(bound) - 1)
    return obj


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
    _add_objective_with_bound(model, prob, blocks_data, cand, pick, ent, ex, n, nb, horizon,
                              bound)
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
    """Every offending pair (b < c) named together in a violation line, and every block
    named alone (widen its candidates -- boundary/self issues, not a pairwise conflict)."""
    pairs, singles = set(), set()
    for v in violations:
        ids = sorted({int(m) for m in VIOLATION_RE.findall(v)})
        if len(ids) == 2:
            pairs.add((ids[0], ids[1]))
        elif len(ids) == 1:
            singles.add(ids[0])
    return pairs, singles


def run_round(prob, bays, round_i, cuts, extra_cap, best_obj, best_sol, hint_assignments,
             horizon, deadline, round_budget):
    """One rebuild-solve-check(-cut) round. Returns (best_obj, best_sol, stop: bool)."""
    cand = build_candidates(prob, bays, hint_assignments, extra_cap)
    bound = best_obj if round_i > 1 else None
    model, pick, ent, ex = build_model(prob, bays, cand, cuts, hint_assignments, bound,
                                       horizon)
    remaining = deadline - time.monotonic()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(round_budget, remaining)
    solver.parameters.num_search_workers = 8
    t0 = time.monotonic()
    status = solver.Solve(model)
    dt = time.monotonic() - t0
    tag = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE",
          cp_model.INFEASIBLE: "MODEL-INFEASIBLE"}.get(status, "none")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f"round {round_i}: solver status={tag} ({dt:.1f}s) -- "
              f"{len(cuts)} cuts so far, stopping (model over-constrained or no time)")
        return best_obj, best_sol, True

    assignments = FC._extract(solver, pick, cand, len(prob["blocks"]), len(bays), ent, ex)
    cand_sol = {"operations": S._build_operations(assignments)}
    rc = check_feasibility(prob, cand_sol)
    if rc["feasible"]:
        improved = rc["objective"] < best_obj - 1e-6
        print(f"round {round_i}: solver={tag} ({dt:.1f}s) CHECKER FEASIBLE "
              f"objective={rc['objective']:,.0f} "
              f"(best so far {best_obj:,.0f}) improved={improved} cuts={len(cuts)}")
        if improved:
            best_obj = rc["objective"]
            best_sol = cand_sol
            out_path = f"dev/lazy_global_cpsat_{INSTANCE}_best.json"
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(best_sol, fh, separators=(",", ":"))
            print(f"  saved new best to {out_path}  Z1={rc['obj1']:.0f} "
                  f"Z2={rc['obj2']:.0f} Z3={rc['obj3']:.0f}")
            if best_obj <= PROMOTION_THRESHOLD:
                print(f"  PROMOTION GATE CLEARED ({best_obj:,.0f} <= "
                      f"{PROMOTION_THRESHOLD:,})")
        return best_obj, best_sol, False

    pairs, singles = extract_violations(rc["violations"])
    new_pairs = pairs - cuts
    cuts |= new_pairs
    for b, c in new_pairs:
        extra_cap[b] = extra_cap.get(b, 0) + WIDEN_STEP
        extra_cap[c] = extra_cap.get(c, 0) + WIDEN_STEP
    for b in singles:
        extra_cap[b] = extra_cap.get(b, 0) + WIDEN_STEP
    print(f"round {round_i}: solver={tag} ({dt:.1f}s) CHECKER INFEASIBLE "
          f"stage={rc['stage']} violations={len(rc['violations'])} "
          f"new_pair_cuts={len(new_pairs)} new_singles={len(singles)} "
          f"total_cuts={len(cuts)}")
    if not new_pairs and not singles:
        print("  no new violation information extracted -- stopping "
              "(cannot make further progress)")
        return best_obj, best_sol, True
    return best_obj, best_sol, False


def main():
    max_rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    total_budget = float(sys.argv[2]) if len(sys.argv) > 2 else 900.0
    round_budget = float(sys.argv[3]) if len(sys.argv) > 3 else 60.0

    prob = json.load(open(os.path.join("dev", "instances2", f"{INSTANCE}.json"),
                          encoding="utf-8"))
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    hint_sol = json.load(open(HINT_SOL_PATH, encoding="utf-8"))
    hint_sol["operations"] = dict(sorted(hint_sol["operations"].items(),
                                        key=lambda kv: int(kv[0])))
    hint_rc = check_feasibility(prob, hint_sol)
    if not hint_rc["feasible"]:
        raise SystemExit(f"hint incumbent infeasible at stage {hint_rc['stage']}")
    hint_assignments, _, _, _ = S._parse_solution(prob, hint_sol)
    horizon = max(a["exit"] for a in hint_assignments.values()) + 5

    print(f"reference objective (v95): {REFERENCE_OBJECTIVE:,}  "
          f"promotion threshold (-5%): {PROMOTION_THRESHOLD:,}")
    print(f"hint objective (recomputed): {hint_rc['objective']:,.0f}  horizon={horizon}")

    cuts: set[tuple[int, int]] = set()
    extra_cap: dict[int, int] = {}
    best_obj = hint_rc["objective"]
    best_sol = hint_sol

    deadline = time.monotonic() + total_budget
    for round_i in range(1, max_rounds + 1):
        if time.monotonic() >= deadline:
            print(f"round {round_i}: out of total budget, stopping")
            break
        best_obj, best_sol, stop = run_round(
            prob, bays, round_i, cuts, extra_cap, best_obj, best_sol, hint_assignments,
            horizon, deadline, round_budget)
        if stop:
            break

    print("\n=== FINAL ===")
    print(f"best objective: {best_obj:,.0f}  (v95 reference {REFERENCE_OBJECTIVE:,}, "
          f"-5% threshold {PROMOTION_THRESHOLD:,})")
    if best_obj <= PROMOTION_THRESHOLD:
        print("PROMOTION GATE: CLEARED -- continue improving, then test prob38")
    elif best_obj < hint_rc["objective"] - 1e-6:
        print("PROMOTION GATE: NOT CLEARED (found an improvement but short of -5%)")
    else:
        print("PROMOTION GATE: NOT CLEARED -- no feasible improvement over v95 found; close it")


if __name__ == "__main__":
    main()
