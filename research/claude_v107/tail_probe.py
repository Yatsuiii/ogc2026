"""Apply the core stack's missing tail phases to a saved settled access solution.

Tests, in the same monotone keep-best style as the core pipeline:
  1. cp_retime.retime (Phase 6 equivalent, per-bay fixed-layout entry re-timing)
  2. cpsat_repair window repair (Phase 5 equivalent) -- only if 1 shows promise

Usage: PYTHONHASHSEED=0 python3 tail_probe.py prob_26 [per_bay_t=15]
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v107_work")
sys.path.insert(0, SUB)

import cp_retime  # noqa: E402
import _v95_core as core  # noqa: E402
from utils import check_feasibility  # noqa: E402


def main() -> None:
    name = sys.argv[1]
    per_bay_t = float(sys.argv[2]) if len(sys.argv) > 2 else 15.0
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, inst_dir, f"{name}.json")) as fh:
        prob = json.load(fh)
    with open(os.path.join(ROOT, "research/claude_v107", f"arm_{name}.json")) as fh:
        sol = json.load(fh)

    rc = check_feasibility(prob, sol)
    print(f"{name} settled: obj={rc['objective']:,.0f} Z1={rc['obj1']} "
          f"Z2={rc['obj2']} Z3={rc['obj3']} feasible={rc['feasible']}")

    assignments, _, _, _ = core._parse_solution(prob, sol)
    t0 = time.monotonic()
    n = cp_retime.retime(prob, assignments, time.monotonic() + 120.0,
                         per_bay_t=per_bay_t)
    dt = time.monotonic() - t0
    if n <= 0:
        print(f"cp_retime: no bay improved ({dt:.1f}s)")
        return
    cand = {"operations": core._build_operations(assignments)}
    crc = check_feasibility(prob, cand)
    delta = crc["objective"] - rc["objective"] if crc["feasible"] else float("nan")
    print(f"cp_retime: {n} bay(s) changed in {dt:.1f}s -> "
          f"feasible={crc['feasible']} obj={crc['objective']:,.0f} "
          f"delta={delta:+,.0f} ({delta / rc['objective'] * 100:+.2f}%) "
          f"Z1={crc['obj1']} Z2={crc['obj2']} Z3={crc['obj3']}")


if __name__ == "__main__":
    main()
