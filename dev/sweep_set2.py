"""Feasibility sweep of train-set2 (prob_21..40) with the 2026-06-12 baseline
and utils. Primary question: feasible on ALL instances (infeasible = -1 on the
leaderboard). Objective quality is secondary at this budget.

Writes dev/results/set2_sweep.csv incrementally, one fsynced row per instance.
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
INSTANCES_DIR = os.path.join(HERE, "instances2")
OUT = os.path.join(HERE, "results", os.environ.get("OUT", "set2_sweep_v7.csv"))

BUDGET = float(os.environ.get("SWEEP_BUDGET", "120"))
COOLDOWN = float(os.environ.get("SWEEP_COOLDOWN", "20"))

FIELDS = ["instance", "blocks", "bays", "feasible", "obj", "z1", "z2", "z3",
          "elapsed", "error"]


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    _ids = os.environ.get("INSTS", "")
    _ids = [int(s) for s in _ids.split(",") if s.strip()] if _ids else list(range(21, 41))
    paths = [os.path.join(INSTANCES_DIR, f"prob_{i}.json") for i in _ids]

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="") as f:
        csv.DictWriter(f, fieldnames=FIELDS).writeheader()

    print(f"=== train-set2 sweep @ {BUDGET:.0f}s -> {OUT} ===", flush=True)
    for idx, path in enumerate(paths):
        name = os.path.basename(path).replace(".json", "")
        with open(path) as fh:
            prob = json.load(fh)
        nb, nbay = len(prob["blocks"]), len(prob["bays"])

        err = None
        t0 = time.monotonic()
        try:
            with redirect_stdout(StringIO()):
                sol = myalgorithm.algorithm(prob, BUDGET)
        except BaseException as e:   # noqa: BLE001 -- capture _Timeout too
            err = f"{type(e).__name__}: {e}"
            traceback.print_exc()
            sol = None
        elapsed = time.monotonic() - t0

        feasible = False
        obj = z1 = z2 = z3 = None
        if sol is not None:
            try:
                with redirect_stdout(StringIO()):
                    r = utils.check_feasibility(prob, sol)
                feasible = r["feasible"]
                obj = r.get("objective")
                z1, z2, z3 = r.get("obj1"), r.get("obj2"), r.get("obj3")
            except Exception as e:   # noqa: BLE001
                err = (err or "") + f" | check: {type(e).__name__}: {e}"

        row = {"instance": name, "blocks": nb, "bays": nbay,
               "feasible": feasible, "obj": obj, "z1": z1, "z2": z2, "z3": z3,
               "elapsed": round(elapsed, 2), "error": err}
        with open(OUT, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
            f.flush()
            os.fsync(f.fileno())

        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        print(f"{name:8s} b{nb:>3d}/{nbay} feas={feasible!s:5s} obj={ostr:>12s} "
              f"{elapsed:6.1f}s{'  ERR=' + err if err else ''}", flush=True)

        if idx < len(paths) - 1:
            time.sleep(COOLDOWN)

    print("=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
