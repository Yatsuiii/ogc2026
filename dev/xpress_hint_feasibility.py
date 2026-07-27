#!/usr/bin/env python3
"""Test the missing incremental-feasibility gate in Phase-1.5 hint realization.

The independent variable is whether a proposed official-sign Xpress hint move is
checked by `_incr_feasible_insert` before insertion. Candidate generation,
ordering, baseline, MIP assignment, and all time limits are shared.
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
    with open(os.path.join(ROOT, "dev", directory, f"prob_{number}.json")) as handle:
        return json.load(handle)


def _baseline(problem: dict, budget: float) -> tuple[dict, dict, float]:
    started = time.monotonic()
    solution = M._run_baseline(
        problem,
        0.60 * budget,
        construct_deadline=started + budget - M._ENTRY_RESERVE,
        hard_deadline=started + M._BASELINE_CAP * budget,
    )
    if solution is None:
        solution = M._trivial_feasible(problem)
    return (
        solution,
        M.check_feasibility(problem, solution),
        time.monotonic() - started,
    )


def _apply(
    checked: bool,
    hint: dict[int, int],
    problem: dict,
    base_solution: dict,
    seconds: float,
) -> dict:
    blocks = problem["blocks"]
    bays = [M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(
        problem, copy.deepcopy(base_solution)
    )
    warm = {block_id: row["bay_id"] for block_id, row in assignments.items()}
    to_move = sorted(
        [
            block_id
            for block_id in hint
            if block_id in assignments
            and hint[block_id] != assignments[block_id]["bay_id"]
        ],
        key=lambda block_id: blocks[block_id]["release_time"],
    )
    deadline = time.monotonic() + seconds
    target_moves = 0
    rejected_by_gate = 0
    for block_id in to_move:
        if time.monotonic() >= deadline:
            break
        target = hint[block_id]
        old = M._remove_block(
            block_id, assignments, placed, schedule, loads, blocks
        )
        new = M._try_place_block(
            block_id,
            problem,
            bays,
            placed,
            schedule,
            loads,
            bay_weights,
            weights["w1"],
            weights["w2"],
            weights["w3"],
            restrict_bay=target,
        )
        if new is None:
            new = M._try_place_block(
                block_id,
                problem,
                bays,
                placed,
                schedule,
                loads,
                bay_weights,
                weights["w1"],
                weights["w2"],
                weights["w3"],
            )
        if (
            new is None
            or (
                checked
                and not M._incr_feasible_insert(
                    problem, bays, assignments, block_id, new
                )
            )
        ):
            if new is not None and checked:
                rejected_by_gate += 1
            M._insert_block(old, placed, schedule, loads, blocks, assignments)
            continue
        M._insert_block(new, placed, schedule, loads, blocks, assignments)
        if new["bay_id"] == target:
            target_moves += 1

    solution = {"operations": M._build_operations(assignments)}
    result = M.check_feasibility(problem, solution)
    changed = sum(
        assignments[block_id]["bay_id"] != warm[block_id] for block_id in warm
    )
    return {
        "checked_gate": checked,
        "requested": len(to_move),
        "target_moves": target_moves,
        "changed_bays": changed,
        "rejected_by_gate": rejected_by_gate,
        "result": result,
        "solution": solution,
    }


def _instance(
    number: int, base_budget: float, solve_seconds: float, apply_seconds: float
) -> dict:
    problem = _load(number)
    base_solution, base_result, base_elapsed = _baseline(problem, base_budget)
    if not base_result.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_baseline",
            "baseline": base_result,
        }
    assignments = M._parse_solution(problem, base_solution)[0]
    warm = {block_id: row["bay_id"] for block_id, row in assignments.items()}
    weights = problem["weights"]
    solved = X.solve_raw_preference(
        problem,
        problem["blocks"],
        M._bay_weights(problem["bays"]),
        M._conflict_overlaps(problem["blocks"]),
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=solve_seconds,
        warm_assign=warm,
        preference_mode="official",
    )
    if solved is None:
        return {"instance": f"prob_{number}", "status": "no_mip_solution"}
    return {
        "instance": f"prob_{number}",
        "status": "ok",
        "baseline_seconds": base_elapsed,
        "baseline": base_result,
        "mip": asdict(solved),
        "unchecked": _apply(
            False, solved.assignment, problem, base_solution, apply_seconds
        ),
        "checked": _apply(
            True, solved.assignment, problem, base_solution, apply_seconds
        ),
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "usage: xpress_hint_feasibility.py <output.json> "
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
    execution_valid = all(row["status"] == "ok" for row in rows)
    checked_feasible = sum(
        bool(row["checked"]["result"].get("feasible"))
        for row in rows
        if row["status"] == "ok"
    )
    nonzero_checked = sum(
        row["checked"]["changed_bays"] > 0
        for row in rows
        if row["status"] == "ok"
    )
    strict_adoptions = sum(
        row["checked"]["result"].get("feasible")
        and row["checked"]["result"]["objective"]
        < row["baseline"]["objective"] - 1e-6
        for row in rows
        if row["status"] == "ok"
    )
    result = {
        "independent_variable": "incremental feasibility gate before hint insertion",
        "base_budget": base_budget,
        "solve_seconds": solve_seconds,
        "apply_seconds": apply_seconds,
        "instances": rows,
        "execution_valid": execution_valid,
        "checked_feasible": checked_feasible,
        "nonzero_checked": nonzero_checked,
        "strict_adoptions": strict_adoptions,
        "mechanism_gate_pass": (
            execution_valid and checked_feasible == 3 and nonzero_checked > 0
        ),
        "competition_gate_pass": (
            execution_valid and checked_feasible == 3 and strict_adoptions > 0
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "execution_valid": execution_valid,
                "checked_feasible": checked_feasible,
                "nonzero_checked": nonzero_checked,
                "strict_adoptions": strict_adoptions,
                "mechanism_gate_pass": result["mechanism_gate_pass"],
                "competition_gate_pass": result["competition_gate_pass"],
                "output": output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
