"""A/B the CP-SAT repair phase: OGC_CPSAT off vs on, full objective per instance.

The leaderboard scores per-problem RANK (R - n_b, strictly-better), so a 0.1% regression
on a competitive instance costs a full rank step. The bar: CP-SAT-on must MATCH
CP-SAT-off on instances it can't help (no regression) and only IMPROVE where it can.
This flags any instance where on > off (a regression) loudly.

Env: INSTS (default 38,13,18,6,2), DIR (instances), BUDGET (180).
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
import utils  # noqa: E402

INSTS = [s.strip() for s in os.environ.get("INSTS", "38,13,18,6,2").split(",") if s.strip()]
DIR = os.path.join(HERE, os.environ.get("DIR", "instances"))
BUDGET = float(os.environ.get("BUDGET", "180"))


def _run(prob):
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, BUDGET)
        r = utils.check_feasibility(prob, sol)
    return r


def main():
    print(f"=== A/B CP-SAT: budget={BUDGET:.0f}s insts={INSTS} (DIR={os.path.basename(DIR)}) ===")
    regressions = []
    for name in INSTS:
        prob = json.load(open(os.path.join(DIR, f"prob_{name}.json")))
        res = {}
        for label, val in (("off", False), ("on", True)):
            saved = M._CPSAT
            M._CPSAT = val
            try:
                res[label] = _run(prob)
            finally:
                M._CPSAT = saved
        off, on = res["off"], res["on"]
        nb, nbay = len(prob["blocks"]), len(prob["bays"])
        if not off["feasible"] or not on["feasible"]:
            print(f"prob_{name} (b{nb}/{nbay}): FEASIBILITY off={off['feasible']} on={on['feasible']}")
            regressions.append(name)
            continue
        d = off["objective"] - on["objective"]  # >0 means on improved
        tag = "IMPROVE" if d > 1e-6 else ("same" if abs(d) <= 1e-6 else "*** REGRESS ***")
        if d < -1e-6:
            regressions.append(name)
        print(f"prob_{name} (b{nb}/{nbay}): {tag}  off={off['objective']:.0f} on={on['objective']:.0f} (d={d:+.0f})")
        print(f"    off Z1={off['obj1']:.0f} Z2={off['obj2']:.0f} Z3={off['obj3']:.0f} | "
              f"on Z1={on['obj1']:.0f} Z2={on['obj2']:.0f} Z3={on['obj3']:.0f}")
    print(f"\n=== DONE === regressions={regressions or 'NONE'}")


if __name__ == "__main__":
    main()
