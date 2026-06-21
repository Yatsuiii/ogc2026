"""
Spot-check the 5 instances that still regress vs old-validated best at 180s
(prob_2/5/6/7/12), at a realistic grading budget. The hidden limits are
"a few minutes to half an hour"; 180s starved Phase 4 of slack on these.
Question: at 360s, does the engine converge early enough to free slack for the
conservative-slot pipeline, recovering the old basin?

Writes dev/results/spotcheck_regressors_t360.csv incrementally (one flushed row
per instance) so a suspend/reboot never loses completed work. Cool-down between
instances to avoid thermal contamination, with a pre-run speed probe logged.
"""
from __future__ import annotations

import csv
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, "instances")
RESULTS_DIR = os.path.join(HERE, "results")
OUT = os.path.join(RESULTS_DIR, "spotcheck_regressors_t360.csv")

BUDGET = 360.0
COOLDOWN = 75.0
TARGETS = ["prob_2", "prob_5", "prob_6", "prob_7", "prob_12"]

# old-validated best (the bar "every instance should win" must clear or tie)
OLD_BEST = {
    "prob_2": 5480.0, "prob_5": 83424.0, "prob_6": 122913.0,
    "prob_7": 119282.0, "prob_12": 124187.0,
}

FIELDS = ["instance", "feasible", "obj", "old_best", "vs_old_pct",
          "elapsed", "probe_s", "error"]


def _speed_probe() -> float:
    t = time.monotonic()
    x = 0
    for i in range(30_000_000):
        x += i
    return round(time.monotonic() - t, 3)


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(OUT, "w", newline="") as f:
        csv.DictWriter(f, fieldnames=FIELDS).writeheader()
        f.flush()

    base_probe = _speed_probe()
    print(f"=== regressor spot-check @ {BUDGET:.0f}s -> {OUT} ===", flush=True)
    print(f"baseline speed probe (cool): {base_probe}s", flush=True)

    for idx, name in enumerate(TARGETS):
        prob = json.load(open(os.path.join(INSTANCES_DIR, f"{name}.json")))
        probe_s = _speed_probe()
        err = None
        t0 = time.monotonic()
        try:
            with redirect_stdout(StringIO()):
                sol = myalgorithm.algorithm(prob, BUDGET)
        except BaseException as e:   # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
            sol = None
        elapsed = time.monotonic() - t0

        feasible, obj = False, None
        if sol is not None:
            with redirect_stdout(StringIO()):
                r = utils.check_feasibility(prob, sol)
            feasible, obj = r["feasible"], r.get("objective")

        old = OLD_BEST[name]
        vs = ((old - obj) / old * 100) if obj is not None else None
        row = {
            "instance": name, "feasible": feasible, "obj": obj,
            "old_best": old,
            "vs_old_pct": round(vs, 2) if vs is not None else None,
            "elapsed": round(elapsed, 2), "probe_s": probe_s, "error": err,
        }
        with open(OUT, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
            f.flush()
            os.fsync(f.fileno())

        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        vstr = f"{vs:+.1f}%" if vs is not None else "n/a"
        verdict = "WIN/TIE" if (vs is not None and vs >= -0.01) else "REGRESS"
        print(f"{name:8s} feas={feasible!s:5s} obj={ostr:>12s} "
              f"old={old:.0f} vsOld={vstr:>7s} [{verdict}] "
              f"{elapsed:.1f}s probe={probe_s}s", flush=True)

        if idx < len(TARGETS) - 1:
            time.sleep(COOLDOWN)

    print("=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
