"""End-to-end test of cpsat_repair.repair() on the FULL instance: lower objective,
stay grader-feasible. Reuses the cached engine solution from the spike runs."""
import hashlib
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import cpsat_repair  # noqa: E402
import myalgorithm as M  # noqa: E402
import utils  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BUDGET = float(os.environ.get("BUDGET", "180"))
REPAIR_T = float(os.environ.get("REPAIR_T", "90"))
WIN = int(os.environ.get("WIN", "15"))
CPSAT_T = float(os.environ.get("CPSAT_T", "20"))


def _engine_solution(prob):
    key = hashlib.md5(f"{INST}_{BUDGET}_{prob['name']}".encode()).hexdigest()[:12]
    path = f"/tmp/ogc_engine_{key}.json"
    if os.path.exists(path):
        return json.load(open(path))
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, BUDGET)
    json.dump(sol, open(path, "w"))
    return sol


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    sol = _engine_solution(prob)
    r0 = utils.check_feasibility(prob, sol)
    assert r0["feasible"], "engine base infeasible"
    asg, _, _, _ = M._parse_solution(prob, sol)
    print(f"prob_{INST}: base feasible obj={r0['objective']:.0f} "
          f"(Z1={r0['obj1']:.0f} Z2={r0['obj2']:.0f} Z3={r0['obj3']:.0f})")

    t = time.monotonic()
    n = cpsat_repair.repair(prob, asg, deadline=t + REPAIR_T, win=WIN, cands=6, cpsat_t=CPSAT_T)
    el = time.monotonic() - t
    sol2 = {"operations": M._build_operations(asg)}
    r1 = utils.check_feasibility(prob, sol2)
    print(f"  repairs accepted={n}  ({el:.0f}s)")
    if not r1["feasible"]:
        print(f"  >>> REGRESSION: repaired solution INFEASIBLE stage={r1.get('stage')} "
              f"{r1.get('violations', [])[:2]}")
        return
    d = r0["objective"] - r1["objective"]
    print(f"  repaired feasible obj={r1['objective']:.0f} "
          f"(Z1={r1['obj1']:.0f} Z2={r1['obj2']:.0f} Z3={r1['obj3']:.0f})  delta={d:+.0f}")
    print(f"  >>> {'WIN' if d > 1e-6 else 'no gain'}: objective {r0['objective']:.0f} -> {r1['objective']:.0f}")


if __name__ == "__main__":
    main()
