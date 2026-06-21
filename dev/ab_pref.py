"""A/B the preference-relocation pass on the FULL objective (Z1/Z2/Z3), not just
tardiness. The pass targets Z2/Z3, so obj1-only measurement (dev/measure.py) is
blind to it. Verifies two things across instances:

  1. pref-on objective <= pref-off objective  (the pass never regresses the kept
     solution -- it is gated improvement-or-noop, this confirms it empirically).
  2. feasibility preserved and Z1 not worsened (a preference move must not add
     tardiness; the global-objective gate should reject any that would).

Reports the Z2/Z3 deltas so we can see the actual gain. Gurobi is off locally, so
these match the server's non-Gurobi path; the real submission runs Gurobi too.

Env: INSTS (default 2,4,11,18), DIR (instances), BUDGET (90), REPS (1).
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

import myalgorithm  # noqa: E402
import utils  # noqa: E402

INSTS = [s.strip() for s in os.environ.get("INSTS", "2,4,11,18").split(",") if s.strip()]
DIR = os.path.join(HERE, os.environ.get("DIR", "instances"))
BUDGET = float(os.environ.get("BUDGET", "90"))
REPS = int(os.environ.get("REPS", "1"))


def _run(prob):
    with redirect_stdout(StringIO()):
        sol = myalgorithm.algorithm(prob, BUDGET)
        r = utils.check_feasibility(prob, sol)
    return r


def main():
    print(f"=== A/B preference pass: budget={BUDGET:.0f}s reps={REPS} insts={INSTS} ===")
    print("(pref-on = shipped default; pref-off = OGC_PREF_RELOC disabled)\n")
    for name in INSTS:
        prob = json.load(open(os.path.join(DIR, f"prob_{name}.json")))
        best = {}
        for label, val in (("on", True), ("off", False)):
            saved = myalgorithm._PREF_RELOC
            myalgorithm._PREF_RELOC = val
            try:
                bo = None
                for _ in range(REPS):
                    r = _run(prob)
                    if not r["feasible"]:
                        bo = {"feasible": False}
                        break
                    if bo is None or r["objective"] < bo["objective"]:
                        bo = r
                best[label] = bo
            finally:
                myalgorithm._PREF_RELOC = saved
        on, off = best["on"], best["off"]
        nb, nbay = len(prob["blocks"]), len(prob["bays"])
        if not on.get("feasible") or not off.get("feasible"):
            print(f"prob_{name} (b{nb}/{nbay}): INFEASIBLE  on={on.get('feasible')} off={off.get('feasible')}")
            continue
        d_obj = off["objective"] - on["objective"]
        verdict = "WIN" if d_obj > 1e-6 else ("tie" if abs(d_obj) <= 1e-6 else "REGRESS")
        flag = "  <-- Z1 WORSENED" if on["obj1"] > off["obj1"] + 1e-9 else ""
        print(f"prob_{name} (b{nb}/{nbay}): {verdict}  obj {off['objective']:.0f} -> {on['objective']:.0f}  "
              f"(d={d_obj:+.0f})")
        print(f"         on : Z1={on['obj1']:.0f} Z2={on['obj2']:.0f} Z3={on['obj3']:.0f}{flag}")
        print(f"         off: Z1={off['obj1']:.0f} Z2={off['obj2']:.0f} Z3={off['obj3']:.0f}")
    print("\n=== DONE ===")


if __name__ == "__main__":
    main()
