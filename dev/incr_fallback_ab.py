"""Stage 1 audit, part 2: measure the real payoff of an exact fallback for
_incr_feasible_insert's false negatives (dev/incr_shadow_check.py found ~0.76% of
rejections on genuinely new candidates, during normal ejection-chain operation, are false
negatives -- not keep-replay-only). Never accepts anything without the full Stage-5
checker: on a fast-path rejection, falls back to check_feasibility and only rescues the
candidate if the real checker agrees it is feasible.

Runs equal-wall-clock ejection-chain sweeps with and without the fallback from the same
saved incumbent and compares final objectives, to see whether the rescue rate is worth its
overhead (a full check on every rejection, not just the sampled ones).

Usage: incr_fallback_ab.py <sub_dir> <instance> <incumbent_sol> <budget_s>
"""

import json
import os
import sys
import time

sub, instance_path, solution_path = sys.argv[1:4]
budget = float(sys.argv[4])

sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as S  # noqa: E402

with open(instance_path, encoding="utf-8") as fh:
    prob = json.load(fh)
with open(solution_path, encoding="utf-8") as fh:
    sol0 = json.load(fh)
sol0["operations"] = dict(sorted(sol0["operations"].items(), key=lambda kv: int(kv[0])))
rc0 = S.check_feasibility(prob, sol0)
if not rc0["feasible"]:
    raise SystemExit(f"incumbent infeasible at stage {rc0['stage']}")

bays = [S.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
blocks = prob["blocks"]
bay_weights = S._bay_weights(prob["bays"])
w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
_orig = S._incr_feasible_insert


def run(use_fallback: bool) -> tuple[float, int, int]:
    with open(solution_path, encoding="utf-8") as fh:
        sol = json.load(fh)
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    AS, PL, SC, LD = S._parse_solution(prob, sol)
    rescues = [0]
    fallback_calls = [0]

    def fb(prob_info, bays_, assignments, Xbid, Xa):
        r = _orig(prob_info, bays_, assignments, Xbid, Xa)
        if r or not use_fallback:
            return r
        fallback_calls[0] += 1
        assignments[Xbid] = Xa
        cand = {"operations": S._build_operations(assignments)}
        full = S.check_feasibility(prob_info, cand)
        del assignments[Xbid]
        if full["feasible"]:
            rescues[0] += 1
            return True
        return False

    S._incr_feasible_insert = fb
    deadline = time.monotonic() + budget
    best = rc0["objective"]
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
    finally:
        S._EJECT_DEPTH, S._EJECT_K = old_depth, old_k
        S._incr_feasible_insert = _orig
    cand = {"operations": S._build_operations(AS)}
    final = S.check_feasibility(prob, cand)
    assert final["feasible"], f"result infeasible at stage {final['stage']}"
    return final["objective"], rescues[0], fallback_calls[0]

base_obj, _, _ = run(use_fallback=False)
fb_obj, rescues, fallback_calls = run(use_fallback=True)

print(f"baseline (no fallback):  {rc0['objective']:,.0f} -> {base_obj:,.0f}  "
      f"({100 * (base_obj - rc0['objective']) / rc0['objective']:+.3f}%)")
print(f"with exact fallback:     {rc0['objective']:,.0f} -> {fb_obj:,.0f}  "
      f"({100 * (fb_obj - rc0['objective']) / rc0['objective']:+.3f}%)")
print(f"fallback: {fallback_calls} full-checker calls, {rescues} rescued "
      f"({100 * rescues / max(1, fallback_calls):.2f}% rescue rate)")
print(f"net vs baseline: {base_obj - fb_obj:+,.0f} "
      f"({100 * (fb_obj - base_obj) / base_obj:+.3f}%)")
