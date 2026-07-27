"""Reproduce the v107 access arm (construct_rung0 + settle, identical budgets) and
SAVE the settled solution, so tail-phase candidates can be probed against the real
arm output. Usage: PYTHONHASHSEED=0 python3 arm_save.py prob_26"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
SUB = os.path.join(ROOT, "archive/workspaces/submission_claude_v107_work")
sys.path.insert(0, SUB)

import _access_graph as access  # noqa: E402
import _v95_core as core  # noqa: E402


def main() -> None:
    name = sys.argv[1]
    idx = int(name.split("_")[1])
    inst_dir = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, inst_dir, f"{name}.json")) as fh:
        prob = json.load(fh)

    core._blk_memo.clear()
    core._base_packs.clear()
    core._order_keys.clear()
    access._reset_order_state()

    # v107 arm budgets at T=300 (baseline_obj path): arm 98s, settle reserve 38s.
    arm_budget = 98.0
    arm_deadline = time.monotonic() + arm_budget
    construct_budget = max(1.0, arm_deadline - 38.0 - time.monotonic() - 2.0)
    t0 = time.monotonic()
    sol, rc = access.construct_rung0(prob, construct_budget)
    t_construct = time.monotonic() - t0
    t0 = time.monotonic()
    sol, rc = access.settle(prob, sol, arm_deadline - 1.0)
    out = os.path.join(ROOT, "research/claude_v107", f"arm_{name}.json")
    with open(out, "w") as fh:
        json.dump(sol, fh)
    print(json.dumps({"name": name, "settled_obj": rc["objective"],
                      "z1": rc["obj1"], "z2": rc["obj2"], "z3": rc["obj3"],
                      "construct_s": round(t_construct, 1),
                      "settle_s": round(time.monotonic() - t0, 1)}))


if __name__ == "__main__":
    main()
