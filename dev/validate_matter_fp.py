"""
Focused 360s validation of the instances that matter for the v7 engine changes
(plateau-yield + iteration slicing + skip-redundant-final-rebalance + legacy-first
Phase 4):

  * ex-regressions that Phase 4 must now win/tie vs the old single-instance best
  * big-win guards that the slicing must NOT regress (compared to their v6@180 obj,
    which is already a huge win over the old best)

Writes dev/results/matter_t360_fastplace.csv incrementally. Cool-down + speed probe between
instances to flag thermal contamination.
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
OUT = os.path.join(RESULTS_DIR, "matter_t360_fastplace.csv")

BUDGET = 360.0
COOLDOWN = 60.0

# instance -> (kind, reference_obj). For ex-regressions the reference is the old
# single-instance best (must win/tie). For big-win guards it is the v6@180 obj
# (must not regress; already far below the old best).
# big-win guards FIRST: they are the dense instances where fast-place actually
# activates, so they carry the real regression risk and must land before any
# suspend can truncate the run. regress targets (small bays, fast-place mostly a
# no-op) follow.
TARGETS = {
    "prob_13": ("bigwin", 156379.0),
    "prob_14": ("bigwin", 303602.0),
    "prob_18": ("bigwin", 81060.0),
    "prob_20": ("bigwin", 773951.0),
    "prob_2":  ("regress", 5480.0),
    "prob_3":  ("regress", 91840.0),
    "prob_5":  ("regress", 83424.0),
    "prob_6":  ("regress", 122913.0),
    "prob_7":  ("regress", 119282.0),
    "prob_12": ("regress", 124187.0),
}

FIELDS = ["instance", "kind", "feasible", "obj", "ref", "vs_ref_pct",
          "verdict", "elapsed", "probe_s", "error"]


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
    print(f"=== matter validation @ {BUDGET:.0f}s -> {OUT} ===", flush=True)
    print(f"baseline speed probe (cool): {base_probe}s", flush=True)

    names = list(TARGETS)
    for idx, name in enumerate(names):
        kind, ref = TARGETS[name]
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

        vs = ((ref - obj) / ref * 100) if obj is not None else None
        # regress targets must reach >= ref (vs >= ~0); bigwin guards must not
        # rise above ref by more than a small tolerance (vs >= -1%).
        tol = -0.01 if kind == "regress" else -1.0
        verdict = "PASS" if (vs is not None and vs >= tol) else "FAIL"
        row = {
            "instance": name, "kind": kind, "feasible": feasible, "obj": obj,
            "ref": ref, "vs_ref_pct": round(vs, 2) if vs is not None else None,
            "verdict": verdict, "elapsed": round(elapsed, 2),
            "probe_s": probe_s, "error": err,
        }
        with open(OUT, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
            f.flush()
            os.fsync(f.fileno())

        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        vstr = f"{vs:+.1f}%" if vs is not None else "n/a"
        print(f"{name:8s} {kind:7s} feas={feasible!s:5s} obj={ostr:>12s} "
              f"ref={ref:.0f} vsRef={vstr:>7s} [{verdict}] "
              f"{elapsed:.0f}s probe={probe_s}s", flush=True)

        if idx < len(names) - 1:
            time.sleep(COOLDOWN)

    print("=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
