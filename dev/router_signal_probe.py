"""Measure the cheap core-baseline/access-rung0 routing signal.

Usage:
    python dev/router_signal_probe.py SUBMISSION_DIR INSTANCE_JSON [RUNG_SECONDS]

This is diagnostic only. It runs the same uncapped Phase-1 baseline used by the core,
then the access arm's validated rung-0 constructor, and reports checker-authoritative
objective components. It does not settle either arm or modify a submission tree.
"""

from __future__ import annotations

import json
import os
import sys
import time


if len(sys.argv) not in (3, 4):
    raise SystemExit(__doc__)

submission_dir = os.path.abspath(sys.argv[1])
instance_path = sys.argv[2]
rung_seconds = float(sys.argv[3]) if len(sys.argv) == 4 else 60.0
sys.path.insert(0, submission_dir)

import _access_graph as access  # noqa: E402
import _v95_core as core  # noqa: E402
from utils import check_feasibility  # noqa: E402


with open(instance_path, encoding="utf-8") as handle:
    problem = json.load(handle)


def compact(result: dict) -> dict:
    return {
        "objective": result["objective"],
        "z1": result["obj1"],
        "z2": result["obj2"],
        "z3": result["obj3"],
    }


started = time.monotonic()
baseline_solution = core._run_baseline(problem, 180.0)
if baseline_solution is None:
    raise RuntimeError("core baseline aborted")
baseline_result = check_feasibility(problem, baseline_solution)
if not baseline_result["feasible"]:
    raise RuntimeError(f"core baseline infeasible at stage {baseline_result['stage']}")
baseline_seconds = time.monotonic() - started

# Match v99's clean handoff into the access arm. The baseline solution remains valid,
# while all per-run geometry/order state is reset before constructing the other basin.
core._blk_memo.clear()
core._base_packs.clear()
core._order_keys.clear()
access._reset_order_state()

rung_started = time.monotonic()
rung_solution, rung_result = access.construct_rung0(problem, rung_seconds)
rung_elapsed = time.monotonic() - rung_started
if not rung_result["feasible"]:
    raise RuntimeError(f"access rung-0 infeasible at stage {rung_result['stage']}")

report = {
    "instance": os.path.basename(instance_path),
    "baseline": compact(baseline_result),
    "baseline_seconds": round(baseline_seconds, 3),
    "rung0": compact(rung_result),
    "rung0_seconds": round(rung_elapsed, 3),
    "ratio": rung_result["objective"] / baseline_result["objective"],
}
print("ROUTER_SIGNAL " + json.dumps(report, sort_keys=True), flush=True)
