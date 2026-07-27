"""Real-batch runner that SAVES each instance's [Alg]/[Race] phase log, for
diagnosing wall-depth trajectory bifurcations (prob_27's 1.44M attractor gap).

Usage: PYTHONHASHSEED=0 python3 batch_logged.py <sub_dir> <run_tag> [start=25]
Logs -> research/claude_v107/logs/<run_tag>/<inst>.log
"""

import json
import os
import subprocess
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
LOGD = os.path.join(ROOT, "research/claude_v107/logs")

RUNNER = r"""
import sys, os, json, time
sub, inst, T, logf = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M
prob = json.load(open(inst))
t0 = time.monotonic()
log = open(logf, "w", buffering=1)
sys.stdout = log
sol = M.algorithm(prob, T)
rc = M.check_feasibility(prob, sol)
sys.stdout = sys.__stdout__
print(json.dumps({"obj": rc["objective"] if rc["feasible"] else None,
                  "feasible": rc["feasible"],
                  "sec": round(time.monotonic() - t0, 1)}))
"""


def main() -> None:
    sub, tag = sys.argv[1], sys.argv[2]
    start = int(sys.argv[3]) if len(sys.argv) > 3 else 25
    outd = os.path.join(LOGD, tag)
    os.makedirs(outd, exist_ok=True)
    rpath = os.path.join(outd, "_runner.py")
    with open(rpath, "w") as f:
        f.write(RUNNER)
    insts = [(f"prob_{i}",
              os.path.join(ROOT, "dev/instances" if i <= 20 else "dev/instances2",
                           f"prob_{i}.json"))
             for i in range(start, start + 8)]
    t0 = time.monotonic()
    procs = [(n, subprocess.Popen(
        [sys.executable, rpath, sub, p, "300", os.path.join(outd, f"{n}.log")],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=ROOT, text=True))
        for n, p in insts]
    results = {}
    for n, p in procs:
        results[n] = json.loads(p.communicate()[0].strip().splitlines()[-1])
        print(f"{n:>8}: {results[n]['obj']:>13,.0f} [{results[n]['sec']}s]",
              flush=True)
    with open(os.path.join(outd, "summary.json"), "w") as f:
        json.dump(results, f, indent=1, sort_keys=True)
    print(f"wall={time.monotonic() - t0:.0f}s -> {outd}")


if __name__ == "__main__":
    main()
