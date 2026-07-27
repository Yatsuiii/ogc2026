"""Settle a raw constructed solution with v102's monotone settlement engine.

Runs in its own process, importing ONLY the v102 work-dir modules, so the raw
solution (a plain operations dict written by run.py --out) is settled by exactly
the engine the shipped pipeline uses. Keep-best gated: reports both raw and
settled, and the settled result is only adopted if it is feasible and strictly
better (the engine is not itself strictly monotone; the caller gates it, as
anchor_portfolio does).

Usage: python3 settle_run.py <instance.json> <raw_sol.json> [budget_s]
"""
from __future__ import annotations

import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_V102 = os.path.join(_ROOT, "archive/workspaces/submission_v102_router_work")
sys.path.insert(0, _V102)

from utils import check_feasibility  # noqa: E402
import _access_graph as access  # noqa: E402

# v102 reference objectives per proxy/witness (given in the mission brief).
V102_REF = {"prob_32": 4_438_944, "prob_34": 1_603_897, "prob_37": 4_984_153}


def _zline(tag: str, rc: dict) -> str:
    if not rc["feasible"]:
        return f"{tag:<9} INFEASIBLE stage={rc['stage']}"
    return (f"{tag:<9} obj={rc['objective']:>14,.0f} "
            f"Z1={rc['obj1']:>7.0f} Z2={rc['obj2']:>7.0f} Z3={rc['obj3']:>7.0f}")


def main() -> None:
    instance_path = sys.argv[1]
    raw_path = sys.argv[2]
    budget = float(sys.argv[3]) if len(sys.argv) > 3 else 120.0

    with open(instance_path) as f:
        prob = json.load(f)
    with open(raw_path) as f:
        raw_sol = json.load(f)

    raw_rc = check_feasibility(prob, raw_sol)
    print(_zline("raw", raw_rc))
    if not raw_rc["feasible"]:
        print("raw solution infeasible -- cannot settle")
        return

    t0 = time.monotonic()
    settled_sol, settled_rc = access.settle(prob, raw_sol, t0 + budget)
    settle_s = time.monotonic() - t0
    print(_zline("settled", settled_rc) + f"  ({settle_s:.1f}s)")

    if settled_rc["feasible"] and settled_rc["objective"] < raw_rc["objective"]:
        best_rc, best_sol = settled_rc, settled_sol
    else:
        best_rc, best_sol = raw_rc, raw_sol
    ref = V102_REF.get(prob.get("name", ""))
    if ref:
        delta = (best_rc["objective"] - ref) / ref * 100.0
        print(f"best={best_rc['objective']:,.0f}  vs v102 {prob['name']} {ref:,} -> {delta:+.2f}%")
    else:
        print(f"best={best_rc['objective']:,.0f}  (no v102 reference for {prob.get('name','?')})")
    out = raw_path.replace(".json", "_settled.json")
    with open(out, "w") as f:
        json.dump(best_sol, f)
    print(f"wrote best -> {out}")


if __name__ == "__main__":
    main()
