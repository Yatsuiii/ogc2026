"""Cheap access-basin discriminator probe.

Runs the v102 baseline greedy (reused later by the core arm, so ~free) plus a
minimal-width from-empty access construct (BEAM=1, CHOOSE=1, PLACE_BRANCH=1,
LOOKAHEAD=0 -- effectively greedy EDD with the access placement scoring), and
reports both objectives, their ratio, and wall times. Purpose: test whether this
~5-15s probe separates access-basin instances from core-basin instances as well
as the 40-60s polished rung-0 does, so the router can skip the expensive rung-0
on obvious core basins.

Usage: PYTHONHASHSEED=0 python3 cheap_probe.py prob_27 [out_json]
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v102_work")
sys.path.insert(0, SUB)

import _access_graph as access  # noqa: E402
import _v95_core as core  # noqa: E402
from utils import check_feasibility  # noqa: E402

CHEAP_RUNG = dict(BEAM=1, FRONTIER=1, CHOOSE=1, MACRO=3, PLACE_BRANCH=1,
                  LOOKAHEAD=0, ROLLOUT=False, FUSED_EXPAND=False,
                  ORDER_MODE="edd")


def _objective(prob, sol):
    try:
        rc = check_feasibility(prob, sol)
    except Exception:  # noqa: BLE001
        return None
    return rc["objective"] if rc.get("feasible") else None


def main() -> None:
    name = sys.argv[1]
    out_path = (sys.argv[2] if len(sys.argv) > 2
                else os.path.join(ROOT, "research/claude_v102",
                                  f"cheap_{name}.json"))
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, inst_dir, f"{name}.json")) as fh:
        prob = json.load(fh)

    rec: dict = {"name": name, "n_blocks": len(prob["blocks"]),
                 "n_bays": len(prob["bays"]), "weights": prob["weights"]}

    T = 300.0
    started = time.monotonic()
    deadline = started + T
    t0 = time.monotonic()
    baseline_sol = core._run_baseline(
        prob, 0.60 * (T - 99.0), deadline - core._ENTRY_RESERVE, deadline - 2.0)
    rec["baseline_cost"] = round(time.monotonic() - t0, 2)
    rec["baseline_obj"] = (_objective(prob, baseline_sol)
                           if baseline_sol is not None else None)

    core._blk_memo.clear()
    core._base_packs.clear()
    core._order_keys.clear()
    access._reset_order_state()

    access._apply_rung(CHEAP_RUNG)
    t0 = time.monotonic()
    try:
        _sol, rc = access.construct(prob, 30.0)
        rec["cheap_obj"] = rc["objective"]
    except Exception as exc:  # noqa: BLE001
        rec["cheap_error"] = str(exc)
        rec["cheap_obj"] = None
    rec["cheap_s"] = round(time.monotonic() - t0, 2)
    if rec["cheap_obj"] is not None and rec["baseline_obj"]:
        rec["cheap_ratio"] = round(rec["cheap_obj"] / rec["baseline_obj"], 4)

    with open(out_path, "w") as fh:
        json.dump(rec, fh, indent=1, sort_keys=True)
    print(json.dumps(rec, sort_keys=True))


if __name__ == "__main__":
    main()
