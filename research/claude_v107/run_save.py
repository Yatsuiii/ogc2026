"""Run the v107-candidate pipeline on one instance at T=300 and save the solution
(for use as an exact-solve hint). Usage: PYTHONHASHSEED=0 python3 run_save.py prob_25"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
sys.path.insert(0, os.path.join(ROOT, "archive/workspaces/submission_claude_v107_work"))

import myalgorithm as MA  # noqa: E402


def main() -> None:
    name = sys.argv[1]
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    prob = json.load(open(os.path.join(ROOT, inst_dir, f"{name}.json")))
    t0 = time.monotonic()
    sol = MA.algorithm(prob, 300.0)
    rc = MA.check_feasibility(prob, sol)
    out = os.path.join(ROOT, "research/claude_v107", f"sol_{name}_300.json")
    with open(out, "w") as fh:
        json.dump(sol, fh, separators=(",", ":"))
    print(json.dumps({"name": name, "obj": rc["objective"],
                      "feasible": rc["feasible"],
                      "sec": round(time.monotonic() - t0, 1), "out": out}))


if __name__ == "__main__":
    main()
