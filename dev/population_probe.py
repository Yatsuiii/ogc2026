"""Stage 2 population probe: race genuinely diverse full constructors against v95's own
EDD-greedy construction, all under equal settlement, to see whether any family reaches a
better basin than v95's own. See archive/submissions/submission_v96_population/constructors.py for what makes
each family structurally different (not just seed/sort noise on the same rule).

Protocol:
  1. Build every arm from EMPTY: v95's own baseline (protected reference) plus
     min_slack, regret, congestion, and N grasp seeds.
  2. Measure diversity vs the v95 arm (bay-assignment distance, insertion-order distance) --
     drop anything that is basically a clone before spending settlement time on it.
  3. Give every surviving arm an EQUAL short settlement: repeated _ejection_chain_pass to
     stall, one _xbay_relocate_pass sweep, one _deep_room_pass sweep, all under the SAME
     fixed wall-clock budget (this is "the existing engine", reused directly -- not
     reimplemented -- deliberately excluding _phase_restarts, which reruns its OWN baseline
     variants and would overwrite the constructor's diversity rather than polish it).
  4. Race: after equal settlement, give extra time only to the best two arms.

Usage: population_probe.py <instance_json> <settle_s> <race_s> [grasp_seeds]
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath("archive/submissions/submission_v96_population"))
import baseline_greedy as bg  # noqa: E402
import myalgorithm as S  # noqa: E402
import constructors as C  # noqa: E402

instance_path = sys.argv[1]
settle_s = float(sys.argv[2])
race_s = float(sys.argv[3])
grasp_seeds = [int(v) for v in sys.argv[4].split(",")] if len(sys.argv) > 4 else [1, 2]

prob = json.load(open(instance_path, encoding="utf-8"))
bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
bay_weights = S._bay_weights(prob["bays"])
w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))


def bay_vector(sol: dict) -> dict[int, int]:
    AS, _, _, _ = S._parse_solution(prob, sol)
    return {bid: a["bay_id"] for bid, a in AS.items()}


def order_vector(sol: dict) -> list[int]:
    AS, _, _, _ = S._parse_solution(prob, sol)
    return sorted(AS, key=lambda b: AS[b]["entry"])


def diversity(ref_bay, ref_order, sol) -> tuple[float, float]:
    bay = bay_vector(sol)
    same_bay = sum(1 for b in bay if bay[b] == ref_bay.get(b)) / max(1, len(bay))
    order = order_vector(sol)
    pos = {b: i for i, b in enumerate(order)}
    ref_pos = {b: i for i, b in enumerate(ref_order)}
    n = len(order)
    disp = sum(abs(pos[b] - ref_pos.get(b, pos[b])) for b in pos) / max(1, n * n)
    return 1.0 - same_bay, disp


def settle(sol: dict, budget: float) -> tuple[dict, float]:
    sol = dict(sol)
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    rc = S.check_feasibility(prob, sol)
    if not rc["feasible"]:
        return sol, float("inf")
    AS, PL, SC, LD = S._parse_solution(prob, sol)
    deadline = time.monotonic() + budget
    best = rc["objective"]
    old_depth, old_k = S._EJECT_DEPTH, S._EJECT_K
    S._EJECT_DEPTH, S._EJECT_K = 2, 12
    try:
        while time.monotonic() < deadline - 0.5:
            before = best
            best = S._ejection_chain_pass(
                prob, bays, blocks, bay_weights, w1, w2, w3,
                AS, PL, SC, LD, best, deadline - 0.5)
            if best >= before - 1e-6:
                break
        if time.monotonic() < deadline - 0.5:
            S._xbay_relocate_pass(prob, bays, blocks, bay_weights, w1, w2, w3,
                                  AS, PL, SC, LD, deadline - 0.2)
        if time.monotonic() < deadline - 0.5:
            S._deep_room_pass(prob, bays, blocks, bay_weights, w1, w2, w3,
                              AS, PL, SC, LD, deadline)
    finally:
        S._EJECT_DEPTH, S._EJECT_K = old_depth, old_k
    cand = {"operations": S._build_operations(AS)}
    final = S.check_feasibility(prob, cand)
    if not final["feasible"]:
        return sol, float("inf")
    return cand, final["objective"]


print(f"=== {os.path.basename(instance_path)}  settle={settle_s}s  race={race_s}s ===")

t0 = time.monotonic()
v95_raw = bg.greedyalgorithm(prob, 30.0)
print(f"v95 baseline construction: {time.monotonic() - t0:.1f}s")
ref_bay = bay_vector(v95_raw)
ref_order = order_vector(v95_raw)

arms: dict[str, dict] = {"v95_baseline": v95_raw}
t0 = time.monotonic()
arms["min_slack"] = C.construct_min_slack(prob)
arms["regret"] = C.construct_regret(prob)
arms["congestion"] = C.construct_congestion(prob, price_weight=0.5)
for s in grasp_seeds:
    arms[f"grasp_s{s}"] = C.construct_grasp(prob, seed=s)
print(f"constructors built: {time.monotonic() - t0:.1f}s")

print(f"{'arm':16s} {'raw_obj':>14s} {'bay_dist':>9s} {'order_dist':>11s}")
for name, sol in arms.items():
    rc = S.check_feasibility(prob, sol)
    if name == "v95_baseline":
        bd, od = 0.0, 0.0
    else:
        bd, od = diversity(ref_bay, ref_order, sol)
    print(f"{name:16s} {rc.get('objective', -1):>14,.0f} {bd:>9.3f} {od:>11.4f}"
          f"{'  INFEASIBLE' if not rc['feasible'] else ''}")

print(f"\n--- equal settlement, {settle_s}s each ---")
settled: dict[str, tuple[dict, float]] = {}
for name, sol in arms.items():
    t0 = time.monotonic()
    out_sol, obj = settle(sol, settle_s)
    dt = time.monotonic() - t0
    settled[name] = (out_sol, obj)
    print(f"{name:16s} settled_obj={obj:>14,.0f}  ({dt:.1f}s)")

ranked = sorted(settled.items(), key=lambda kv: kv[1][1])
v95_settled_obj = settled["v95_baseline"][1]
print(f"\nv95_baseline settled objective (the bar to beat): {v95_settled_obj:,.0f}")
for name, (_, obj) in ranked:
    delta = 100 * (obj - v95_settled_obj) / v95_settled_obj
    print(f"  {name:16s} {obj:>14,.0f}  {delta:+.2f}% vs v95_baseline")

if race_s > 0:
    top2 = [name for name, _ in ranked if name != "v95_baseline"][:2]
    print(f"\n--- race: extra {race_s}s each for {top2} ---")
    for name in top2:
        sol, obj = settled[name]
        t0 = time.monotonic()
        out_sol, new_obj = settle(sol, race_s)
        dt = time.monotonic() - t0
        print(f"{name:16s} {obj:>14,.0f} -> {new_obj:>14,.0f}  "
              f"({100 * (new_obj - v95_settled_obj) / v95_settled_obj:+.2f}% vs v95, {dt:.1f}s)")
