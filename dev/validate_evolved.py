"""
Validation of the EVOLVED config (cap=0.6 + new engine + SIGALRM/trivial-fallback
hardening) across all 20 real prob instances at 180s.

Writes results to dev/results/evolved_t180.csv INCREMENTALLY (one row flushed per
instance) so a battery death / reboot never loses completed work -- the prior run
died in /tmp and lost everything.

Flags [SLEEP-CONTAMINATED] when wall-clock > budget+5 (laptop suspend during run).
Compares each instance to the stored Jun-3 table (baseline + old-engine "ours").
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
RESULTS_DIR = os.path.join(HERE, "results")
OUT = os.path.join(RESULTS_DIR, "candidate_v7_t360.csv")

BUDGET = 360.0
COOLDOWN = 60.0   # idle seconds between instances to let the CPU recover from throttle


def _speed_probe() -> float:
    """Fixed CPU workload; returns seconds. Higher => machine is throttled/loaded.
    Lets us detect (post-hoc) which instance runs happened under reduced throughput."""
    t = time.monotonic()
    x = 0
    for i in range(30_000_000):
        x += i
    return round(time.monotonic() - t, 3)

# Stored Jun-3 reference: instance -> (baseline_obj, old_ours_obj)
REF = {
    "prob_1":  (4454596.0, 156607.0),
    "prob_2":  (10760.0, 5480.0),
    "prob_3":  (385177.0, 91840.0),
    "prob_4":  (1578890.0, 185568.0),
    "prob_5":  (125602.0, 83424.0),
    "prob_6":  (3771711.0, 122913.0),
    "prob_7":  (1340149.0, 119282.0),
    "prob_8":  (11252.0, 11252.0),
    "prob_9":  (4929221.0, 160060.0),
    "prob_10": (1051863.0, 160233.0),
    "prob_11": (13388102.0, 2036608.0),
    "prob_12": (1239742.0, 124187.0),
    "prob_13": (6020377.0, 1310544.0),
    "prob_14": (44946547.0, 12858179.0),
    "prob_15": (3352326.0, 80997.0),
    "prob_16": (138796.0, 116066.0),
    "prob_17": (1090004.0, 112698.0),
    "prob_18": (52607177.0, 6877887.0),
    "prob_19": (6651779.0, 142144.0),
    "prob_20": (None, 8299688.0),   # baseline INFEASIBLE on prob_20
}

FIELDS = ["instance", "blocks", "bays", "feasible", "obj", "z1", "z2", "z3",
          "elapsed", "probe_s", "contaminated", "baseline_obj", "old_ours_obj",
          "vs_baseline_pct", "vs_old_pct", "error"]


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    paths = sorted(
        os.path.join(INSTANCES_DIR, f"prob_{i}.json") for i in range(1, 21))

    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        f.flush()

    print(f"=== CANDIDATE validation @ {BUDGET:.0f}s (cooldown={COOLDOWN:.0f}s) -> {OUT} ===",
          flush=True)
    base_probe = _speed_probe()
    print(f"baseline speed probe (cool machine): {base_probe}s", flush=True)
    for idx, path in enumerate(paths):
        name = os.path.basename(path).replace(".json", "")
        with open(path) as fh:
            prob = json.load(fh)
        nb, nbay = len(prob["blocks"]), len(prob["bays"])

        probe_s = _speed_probe()   # throttle gauge right before this instance

        buf = StringIO()
        err = None
        t0 = time.monotonic()
        try:
            with redirect_stdout(buf):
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

        contaminated = elapsed > BUDGET + 5.0
        b_obj, old_obj = REF.get(name, (None, None))
        vs_b = ((b_obj - obj) / b_obj * 100) if (b_obj and obj is not None) else None
        vs_o = ((old_obj - obj) / old_obj * 100) if (old_obj and obj is not None) else None

        # throttled if the pre-run probe was >25% slower than the cool baseline
        throttled = probe_s > base_probe * 1.25
        row = {
            "instance": name, "blocks": nb, "bays": nbay,
            "feasible": feasible, "obj": obj, "z1": z1, "z2": z2, "z3": z3,
            "elapsed": round(elapsed, 2), "probe_s": probe_s,
            "contaminated": contaminated,
            "baseline_obj": b_obj, "old_ours_obj": old_obj,
            "vs_baseline_pct": round(vs_b, 2) if vs_b is not None else None,
            "vs_old_pct": round(vs_o, 2) if vs_o is not None else None,
            "error": err,
        }
        with open(OUT, "a", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
            f.flush()
            os.fsync(f.fileno())

        flag = "  [SLEEP-CONTAMINATED]" if contaminated else ""
        if throttled:
            flag += f"  [THROTTLED probe={probe_s}s vs {base_probe}s]"
        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        vbs = f"{vs_b:+.1f}%" if vs_b is not None else "  n/a"
        vos = f"{vs_o:+.1f}%" if vs_o is not None else "  n/a"
        print(f"{name:8s} b{nb:>3d}/{nbay} feas={feasible!s:5s} "
              f"obj={ostr:>12s} (Z1={z1} Z2={z2} Z3={z3}) "
              f"{elapsed:6.1f}s probe={probe_s}s vsBase={vbs:>7s} vsOld={vos:>7s}{flag}",
              flush=True)

        if idx < len(paths) - 1:
            time.sleep(COOLDOWN)   # let the CPU cool before the next instance

    print("=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
