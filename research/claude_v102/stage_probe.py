"""Instrumented replica of the archived submission_v102_router pre-core stages.

Replays the exact stage sequence and budget arithmetic of `myalgorithm.algorithm`
(baseline probe -> rung-0 construct -> polish -> ratio decision -> settle) with
identical budgets at T=300, but STOPS before the core arm and logs every stage's
wall time and authoritative objective. Purpose: verify hypothesis H1 (see REPORT.md)
that prob_27/31/33 pass the 0.90 gate, burn the full access window, and lose anyway.

Usage: PYTHONHASHSEED=0 python3 stage_probe.py prob_27 [T=300] [out_json]
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v102_work")
sys.path.insert(0, SUB)

import _access_graph as access  # noqa: E402
import _v95_core as core  # noqa: E402
from utils import check_feasibility  # noqa: E402


class _Deadline(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Deadline


def _objective(prob, sol):
    try:
        rc = check_feasibility(prob, sol)
    except Exception:  # noqa: BLE001
        return None
    return rc["objective"] if rc.get("feasible") else None


def main() -> None:
    name = sys.argv[1]
    T = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
    out_path = (sys.argv[3] if len(sys.argv) > 3
                else os.path.join(ROOT, "research/claude_v102",
                                  f"stage_{name}_{int(T)}.json"))
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, inst_dir, f"{name}.json")) as fh:
        prob = json.load(fh)

    rec: dict = {"name": name, "T": T,
                 "n_blocks": len(prob["blocks"]), "n_bays": len(prob["bays"]),
                 "weights": prob["weights"]}

    started = time.monotonic()
    deadline = started + T
    access_frac, access_cap, access_min = 0.33, 105.0, 45.0
    core_skip_ratio = 0.90
    access_budget = max(access_min, min(access_frac * T, access_cap))
    access_budget = min(access_budget, T - 5.0)
    rec["access_budget"] = access_budget

    best = core._trivial_feasible(prob)
    rec["trivial_obj"] = _objective(prob, best)

    t0 = time.monotonic()
    expected_core_budget = max(5.0, T - access_budget)
    baseline_sol = core._run_baseline(
        prob, 0.60 * expected_core_budget,
        deadline - core._ENTRY_RESERVE, deadline - 2.0)
    rec["baseline_cost"] = round(time.monotonic() - t0, 2)
    baseline_obj = _objective(prob, baseline_sol) if baseline_sol is not None else None
    rec["baseline_obj"] = baseline_obj

    core._blk_memo.clear()
    core._base_packs.clear()
    core._order_keys.clear()
    access._reset_order_state()

    arm_budget = access_budget - 1.0
    arm_deadline = time.monotonic() + arm_budget
    settle_reserve = min(arm_budget * 0.4, 38.0)
    construct_budget = max(1.0, arm_deadline - settle_reserve - time.monotonic() - 2.0)
    rec["construct_budget"] = round(construct_budget, 2)

    old = signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, max(0.1, access_budget))
    try:
        # construct_rung0 internals, split so raw vs polished are both visible.
        access._reset_order_state()
        access._apply_rung(access._SCHEDULE[0])
        t0 = time.monotonic()
        a_sol, a_rc = access.construct(prob, construct_budget)
        rec["rung0_raw_obj"] = a_rc["objective"]
        rec["rung0_construct_s"] = round(time.monotonic() - t0, 2)
        t0 = time.monotonic()
        if access.POLISH:
            a_sol, a_rc = access._polish(
                prob, a_sol,
                min(time.monotonic() + construct_budget,
                    time.monotonic() + access.POLISH_CAP))
        rec["rung0_polish_s"] = round(time.monotonic() - t0, 2)
        rec["rung0_obj"] = a_rc["objective"]

        if baseline_obj is not None:
            ratio = a_rc["objective"] / baseline_obj
            rec["ratio"] = round(ratio, 4)
            rec["skip_settle"] = ratio >= core_skip_ratio
            if ratio < core_skip_ratio:
                t0 = time.monotonic()
                a_sol, a_rc = access.settle(prob, a_sol, arm_deadline - 1.0)
                rec["settle_s"] = round(time.monotonic() - t0, 2)
                rec["settled_obj"] = a_rc["objective"]
    except _Deadline:
        rec["sigalrm_fired"] = True
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)

    rec["access_arm_total_s"] = round(time.monotonic() - started, 2)
    rec["core_budget_left"] = round(deadline - time.monotonic(), 2)
    with open(out_path, "w") as fh:
        json.dump(rec, fh, indent=1, sort_keys=True)
    print(json.dumps(rec, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
