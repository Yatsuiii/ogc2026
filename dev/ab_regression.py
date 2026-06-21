"""
A/B runner for the engine-structure experiment. Reads OGC_SWEEP_BREAK /
OGC_REBAL_INLOOP from the environment (myalgorithm reads them at import time),
runs the instances named on argv at 180s, appends one row per run to
dev/results/ab_regression.csv (incremental + fsync, survives reboot).

Usage:
    OGC_SWEEP_BREAK=0 OGC_REBAL_INLOOP=0 python3 ab_regression.py prob_1 prob_13 prob_11 prob_14
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
import traceback
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, "instances")
OUT = os.path.join(HERE, "results", "ab_regression.csv")
BUDGET = 180.0
FIELDS = ["config", "instance", "feasible", "obj", "z1", "z2", "z3", "elapsed", "error"]


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    cfg = (f"2phase={int(myalgorithm._TWO_PHASE)},"
           f"break={int(myalgorithm._SWEEP_BREAK)},"
           f"rebal_inloop={int(myalgorithm._REBAL_INLOOP)}")

    if not os.path.exists(OUT):
        with open(OUT, "w", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()
            f.flush()

    print(f"=== A/B cfg [{cfg}] @ {BUDGET:.0f}s ===", flush=True)
    for name in sys.argv[1:]:
        with open(os.path.join(INSTANCES_DIR, f"{name}.json")) as fh:
            prob = json.load(fh)
        err = None
        t0 = time.monotonic()
        try:
            with redirect_stdout(StringIO()):
                sol = myalgorithm.algorithm(prob, BUDGET)
        except BaseException as e:   # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            traceback.print_exc()
            sol = None
        elapsed = time.monotonic() - t0

        feas = False
        obj = z1 = z2 = z3 = None
        if sol is not None:
            with redirect_stdout(StringIO()):
                r = utils.check_feasibility(prob, sol)
            feas, obj = r["feasible"], r.get("objective")
            z1, z2, z3 = r.get("obj1"), r.get("obj2"), r.get("obj3")

        row = {"config": cfg, "instance": name, "feasible": feas, "obj": obj,
               "z1": z1, "z2": z2, "z3": z3, "elapsed": round(elapsed, 2),
               "error": err}
        with open(OUT, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
            f.flush()
            os.fsync(f.fileno())
        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        print(f"[{cfg}] {name:8s} feas={feas!s:5s} obj={ostr:>12s} "
              f"(Z1={z1} Z2={z2} Z3={z3}) {elapsed:6.1f}s", flush=True)
    print(f"=== cfg [{cfg}] DONE ===", flush=True)


if __name__ == "__main__":
    main()
