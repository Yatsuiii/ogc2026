"""Globally retime a rolling-horizon result without changing its layout."""
from __future__ import annotations

import json
import os
import sys
import time

if len(sys.argv) != 6:
    raise SystemExit("retime_result.py SUB_DIR INSTANCE INPUT BUDGET OUTPUT")

sub_dir, instance_path, input_path, budget_s, output_path = sys.argv[1:]
sys.path.insert(0, os.path.abspath(sub_dir))

import _v95_core as core  # noqa: E402
import cp_retime  # noqa: E402
from utils import check_feasibility  # noqa: E402


def main() -> None:
    with open(instance_path, encoding="utf-8") as handle:
        prob = json.load(handle)
    with open(input_path, encoding="utf-8") as handle:
        solution = json.load(handle)
    before = check_feasibility(prob, solution)
    assignments, _placed, _schedule, _loads = core._parse_solution(prob, solution)
    deadline = time.monotonic() + float(budget_s)
    improved = cp_retime.retime(
        prob, assignments, deadline, per_bay_t=max(2.0, float(budget_s) / len(prob["bays"]))
    )
    result = {"operations": core._build_operations(assignments)}
    after = check_feasibility(prob, result)
    print(f"before={before['objective']:.0f} Z1={before['obj1']:.0f}")
    print(f"after={after.get('objective')} Z1={after.get('obj1')} "
          f"improved_bays={improved} feasible={after['feasible']}")
    if after["feasible"]:
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(result, handle, separators=(",", ":"))


if __name__ == "__main__":
    main()
