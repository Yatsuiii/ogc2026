"""Decisive budget-matched integrated test: does congestion-priced construction still win
after v95's COMPLETE downstream pipeline gets to run on it, not just the shallow
ejection+xbay+deeproom settlement dev/population_probe.py used?

Monkeypatches ONLY `_phase1_base` (the Phase 1 construction call inside `_algorithm_inner`)
to return the congestion-priced construction instead of the EDD baseline. Everything else
-- Phase 1.5 Gurobi, Phase 2 reinsertion engine, Phase 3 gate, Phase 4 restarts, CP-SAT/xbay
relocate/retime inside _tail_phases (including the dense tail split), final ejection,
candidate polish -- runs exactly as shipped, through the real `algorithm(prob_info, 300.0)`
entrypoint. Total wall-clock budget is 300s including construction, same as the real v95
run. This is a single run, not two full pipelines: v95's true 300s reference objective is
already on record from dev/v92/sol_v95_p31_300.json (10,753,255) and is not re-run here.

Usage: congestion_integrated_probe.py <instance_json> <budget_s>
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath("archive/submissions/submission_v96_population"))
import myalgorithm as S  # noqa: E402
import constructors as C  # noqa: E402

instance_path = sys.argv[1]
budget = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0

prob = json.load(open(instance_path, encoding="utf-8"))

_orig_phase1_base = S._phase1_base


def _congestion_phase1_base(prob_info, timelimit, t_start, greedy_budget, construct_deadline):
    print("[Probe] Phase 1: congestion-priced construction (replacing EDD baseline) ...")
    return C.construct_congestion(prob_info, price_weight=0.5)


S._phase1_base = _congestion_phase1_base
t0 = time.monotonic()
sol = S.algorithm(prob, budget)
elapsed = time.monotonic() - t0
S._phase1_base = _orig_phase1_base

rc = S.check_feasibility(prob, sol)
print(f"\n=== {os.path.basename(instance_path)}  budget={budget}s  elapsed={elapsed:.1f}s ===")
print(f"congestion-integrated: feasible={rc['feasible']} objective={rc.get('objective')}")
if rc["feasible"]:
    print(f"  Z1={rc['obj1']:.1f} Z2={rc['obj2']:.1f} Z3={rc['obj3']:.1f}")
