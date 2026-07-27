#!/usr/bin/env python3
"""Fixed-baseline realization test for raw versus official Xpress preferences.

The independent variable is only the Phase-1.5 preference coefficient. Each arm
uses the same baseline solution, MIP warm start, model settings, and five-second
hint application path. No engine or restart work is run.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sys
import time
from dataclasses import asdict


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["OGC_RESTARTS"] = "0"
os.environ["PYTHONHASHSEED"] = "0"
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

import xpress_phase15 as X  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402


def _load(number: int) -> dict:
    directory = "instances" if number <= 20 else "instances2"
    path = os.path.join(ROOT, "dev", directory, f"prob_{number}.json")
    with open(path) as handle:
        return json.load(handle)


def _baseline(problem: dict, budget: float) -> tuple[dict, dict, float]:
    started = time.monotonic()
    # Match the Phase-1 timing policy in _algorithm_inner.
    solution = M._run_baseline(
        problem,
        0.60 * budget,
        construct_deadline=started + budget - M._ENTRY_RESERVE,
        hard_deadline=started + M._BASELINE_CAP * budget,
    )
    if solution is None:
        solution = M._trivial_feasible(problem)
    result = M.check_feasibility(problem, solution)
    return solution, result, time.monotonic() - started


def _realize(
    problem: dict,
    base_solution: dict,
    mode: str,
    solve_seconds: float,
    apply_seconds: float,
) -> dict:
    blocks = problem["blocks"]
    bays = [M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    overlaps = M._conflict_overlaps(blocks)
    base_assignments = M._parse_solution(problem, base_solution)[0]
    warm = {block_id: row["bay_id"] for block_id, row in base_assignments.items()}

    solved = X.solve_raw_preference(
        problem,
        blocks,
        bay_weights,
        overlaps,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=solve_seconds,
        warm_assign=warm,
        preference_mode=mode,
    )
    if solved is None:
        return {"mode": mode, "status": "no_mip_solution"}

    assignments, placed, schedule, loads = M._parse_solution(
        problem, copy.deepcopy(base_solution)
    )
    requested = sum(
        solved.assignment[block_id] != warm[block_id] for block_id in warm
    )
    apply_started = time.monotonic()
    moved_to_target = M._apply_bay_hints(
        solved.assignment,
        problem,
        bays,
        blocks,
        bay_weights,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        assignments,
        placed,
        schedule,
        loads,
        apply_started + apply_seconds,
    )
    apply_elapsed = time.monotonic() - apply_started
    solution = {"operations": M._build_operations(assignments)}
    checked = M.check_feasibility(problem, solution)
    realized_changed = sum(
        assignments[block_id]["bay_id"] != warm[block_id] for block_id in warm
    )
    realized_targets = sum(
        assignments[block_id]["bay_id"] == solved.assignment[block_id]
        for block_id in warm
        if solved.assignment[block_id] != warm[block_id]
    )
    return {
        "mode": mode,
        "status": "ok",
        "mip": asdict(solved),
        "requested_changes": requested,
        "moved_to_target_return": moved_to_target,
        "realized_changed_bays": realized_changed,
        "realized_targets": realized_targets,
        "target_realization_rate": (
            realized_targets / requested if requested else 1.0
        ),
        "apply_seconds": apply_elapsed,
        "checked": checked,
    }


def _instance(
    number: int, base_budget: float, solve_seconds: float, apply_seconds: float
) -> dict:
    problem = _load(number)
    base_solution, base_check, base_seconds = _baseline(problem, base_budget)
    if not base_check.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_baseline",
            "baseline": base_check,
        }
    arms = {
        mode: _realize(
            problem, base_solution, mode, solve_seconds, apply_seconds
        )
        for mode in ("raw", "official")
    }
    return {
        "instance": f"prob_{number}",
        "status": "ok",
        "baseline_seconds": base_seconds,
        "baseline": base_check,
        "arms": arms,
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "usage: xpress_sign_realization.py <output.json> "
            "[base_budget=60] [solve_seconds=10] [apply_seconds=5]"
        )
    output = sys.argv[1]
    base_budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    solve_seconds = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0
    apply_seconds = float(sys.argv[4]) if len(sys.argv) > 4 else 5.0
    rows = [
        _instance(number, base_budget, solve_seconds, apply_seconds)
        for number in (1, 21, 38)
    ]
    valid = all(
        row["status"] == "ok"
        and all(
            arm["status"] == "ok" and arm["checked"].get("feasible")
            for arm in row["arms"].values()
        )
        for row in rows
    )
    official_wins = 0
    raw_wins = 0
    ties = 0
    if valid:
        for row in rows:
            raw = row["arms"]["raw"]["checked"]["objective"]
            official = row["arms"]["official"]["checked"]["objective"]
            if official < raw - 1e-6:
                official_wins += 1
            elif raw < official - 1e-6:
                raw_wins += 1
            else:
                ties += 1
    result = {
        "independent_variable": "preference coefficient: raw versus official penalty",
        "base_budget": base_budget,
        "solve_seconds": solve_seconds,
        "apply_seconds": apply_seconds,
        "instances": rows,
        "implementation_valid": valid,
        "official_wins": official_wins,
        "raw_wins": raw_wins,
        "ties": ties,
        "kill_gate_pass": valid and official_wins >= 2 and raw_wins == 0,
    }
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "implementation_valid": valid,
                "official_wins": official_wins,
                "raw_wins": raw_wins,
                "ties": ties,
                "kill_gate_pass": result["kill_gate_pass"],
                "output": output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
