"""Early engine-slope probe: is the reinsertion engine productive on this instance?

Physical motivation: the access constructor wins on space-constrained / packing-bound
instances where the core's reinsertion engine stalls near the baseline; the core wins
on crane/schedule-bound instances where the engine keeps finding big schedule moves.
If that separation shows in the engine's FIRST seconds, the router can read the basin
from the engine's own early trajectory -- and the probe work is reusable as the core
arm's warm start, making the decision nearly free on core-routed instances.

Runs: baseline greedy, then the v95 reinsertion engine in consecutive slices,
recording the objective after each slice.

Usage: PYTHONHASHSEED=0 python3 engine_slope.py prob_31 [slice_s=10] [n_slices=3]
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v102_work")
sys.path.insert(0, SUB)

import _v95_core as core  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def main() -> None:
    name = sys.argv[1]
    slice_s = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    n_slices = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    out_path = os.path.join(ROOT, "research/claude_v102", f"slope_{name}.json")
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, inst_dir, f"{name}.json")) as fh:
        prob = json.load(fh)

    rec: dict = {"name": name, "n_blocks": len(prob["blocks"]),
                 "slice_s": slice_s}
    T = 300.0
    started = time.monotonic()
    t0 = time.monotonic()
    sol = core._run_baseline(prob, 0.60 * (T - 99.0),
                             started + T - core._ENTRY_RESERVE, started + T - 2.0)
    rec["baseline_cost"] = round(time.monotonic() - t0, 2)
    r = check_feasibility(prob, sol)
    if not r["feasible"]:
        rec["error"] = "baseline infeasible"
        print(json.dumps(rec))
        return
    rec["baseline_obj"] = r["objective"]

    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = core._bay_weights(prob["bays"])
    assignments, placed, schedules, loads = core._parse_solution(prob, sol)
    obj = r["objective"]
    traj = []
    for _ in range(n_slices):
        t0 = time.monotonic()
        sol, obj = core._reinsertion_engine(
            prob, bays, prob["blocks"], bay_weights, w1, w2, w3,
            assignments, placed, schedules, loads, obj, t0 + slice_s)
        traj.append({"t": round(time.monotonic() - started - rec["baseline_cost"], 1),
                     "obj": obj})
    rec["traj"] = traj
    rec["slope20"] = round(1.0 - traj[-1]["obj"] / rec["baseline_obj"], 4)
    with open(out_path, "w") as fh:
        json.dump(rec, fh, indent=1, sort_keys=True)
    print(json.dumps(rec, sort_keys=True))


if __name__ == "__main__":
    main()
