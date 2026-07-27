"""Stage 1 audit: does _incr_feasible_insert produce false negatives on GENUINELY NEW
candidate placements during normal engine operation (ejection chain re-homing), or only
on out-of-order replay of a block's own incumbent placement (macro_probe.py's usage)?

Wraps _incr_feasible_insert with a shadow that, whenever it returns False, independently
re-checks the exact same candidate with the real Stage-5 checker (full check_feasibility,
zero approximation) and records whether the two disagree. The original result is always
returned unchanged -- this never alters engine behavior, it only measures.

Usage: incr_shadow_check.py <sub_dir> <instance> <incumbent_sol> <budget_s> [sample_cap]
"""

import json
import os
import sys
import time

sub, instance_path, solution_path = sys.argv[1:4]
budget = float(sys.argv[4])
sample_cap = int(sys.argv[5]) if len(sys.argv) > 5 else 400

sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as S  # noqa: E402

with open(instance_path, encoding="utf-8") as fh:
    prob = json.load(fh)
with open(solution_path, encoding="utf-8") as fh:
    sol = json.load(fh)
sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
rc0 = S.check_feasibility(prob, sol)
if not rc0["feasible"]:
    raise SystemExit(f"incumbent infeasible at stage {rc0['stage']}")

bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
AS, PL, SC, LD = S._parse_solution(prob, sol)

stats = {"calls": 0, "false_results": 0, "shadow_checked": 0, "false_negatives": 0,
         "confirmed_infeasible": 0}
mismatches: list[dict] = []
_orig = S._incr_feasible_insert


def shadow(prob_info, bays_, assignments, Xbid, Xa):
    stats["calls"] += 1
    result = _orig(prob_info, bays_, assignments, Xbid, Xa)
    if result or stats["shadow_checked"] >= sample_cap:
        return result
    stats["false_results"] += 1
    # Xbid is guaranteed absent from assignments per _incr_feasible_insert's own contract.
    assignments[Xbid] = Xa
    cand = {"operations": S._build_operations(assignments)}
    full = S.check_feasibility(prob_info, cand)
    del assignments[Xbid]
    stats["shadow_checked"] += 1
    if full["feasible"]:
        stats["false_negatives"] += 1
        if len(mismatches) < 20:
            mismatches.append({"block_id": Xbid, "candidate": dict(Xa)})
    else:
        stats["confirmed_infeasible"] += 1
    return result


S._incr_feasible_insert = shadow

bay_weights = S._bay_weights(prob["bays"])
w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
deadline = time.monotonic() + budget
best = rc0["objective"]
passes = 0
old_depth, old_k = S._EJECT_DEPTH, S._EJECT_K
S._EJECT_DEPTH, S._EJECT_K = 2, 12
try:
    while time.monotonic() < deadline - 0.5:
        before = best
        best = S._ejection_chain_pass(
            prob, bays, blocks, bay_weights, w1, w2, w3,
            AS, PL, SC, LD, best, deadline - 0.5)
        passes += 1
        if best >= before - 1e-6:
            break
finally:
    S._EJECT_DEPTH, S._EJECT_K = old_depth, old_k

print(f"passes={passes} obj {rc0['objective']:,.0f} -> {best:,.0f}")
print(f"_incr_feasible_insert calls={stats['calls']} "
      f"false_results={stats['false_results']} shadow_checked={stats['shadow_checked']} "
      f"(cap={sample_cap})")
print(f"  of shadow-checked false results: "
      f"false_negatives={stats['false_negatives']}  confirmed_infeasible={stats['confirmed_infeasible']}")
if mismatches:
    print("first false-negative candidates (genuinely new, not keep-replay):")
    for m in mismatches[:5]:
        print(f"  {m}")
