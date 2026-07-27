#!/usr/bin/env python3
"""R2.2 oracle for legal ordering of simultaneous operations.

For production-selected insertions rejected by `_incr_feasible_insert`, preserve
the assignment exactly and enumerate within-type operation order at the inserted
block's tied entry/exit timestamps. EXIT-before-ENTRY remains mandatory.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import itertools
import json
import math
import os
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["OGC_RESTARTS"] = "0"
os.environ["PYTHONHASHSEED"] = "0"
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

import timing_domain_oracle as O  # noqa: E402


def _time_variants(operations: list[dict]) -> list[list[dict]]:
    exits = [op for op in operations if op["type"] == "EXIT"]
    entries = [op for op in operations if op["type"] == "ENTRY"]
    return [
        list(exit_order) + list(entry_order)
        for exit_order in itertools.permutations(exits)
        for entry_order in itertools.permutations(entries)
    ]


def _enumerate_orders(
    problem: dict,
    solution: dict,
    affected_times: list[str],
    max_orders: int,
) -> tuple[dict | None, dict | None, int, int, bool]:
    variants = []
    total = 1
    default_present = True
    for time_key in affected_times:
        time_variants = _time_variants(solution["operations"][time_key])
        variants.append((time_key, time_variants))
        total *= len(time_variants)
        default_present = default_present and any(
            value == solution["operations"][time_key] for value in time_variants
        )
    if total > max_orders:
        return None, None, 0, total, default_present
    checked = 0
    for choices in itertools.product(*(value for _, value in variants)):
        candidate = copy.deepcopy(solution)
        for (time_key, _), operations in zip(variants, choices):
            candidate["operations"][time_key] = operations
        checked += 1
        result = M.check_feasibility(problem, candidate)
        if result.get("feasible"):
            return result, candidate, checked, total, default_present
    return None, None, checked, total, default_present


def _target(
    problem: dict,
    solution: dict,
    incumbent: dict,
    block_id: int,
    max_orders: int,
) -> dict:
    bays = [
        M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])
    ]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(problem, solution)
    old = M._remove_block(
        block_id, assignments, placed, schedule, loads, problem["blocks"]
    )
    proposed = M._try_place_block(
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
    if proposed is None:
        return {"block_id": block_id, "status": "no_proposal"}
    incremental = M._incr_feasible_insert(
        problem, bays, assignments, block_id, proposed
    )
    if incremental:
        return {"block_id": block_id, "status": "incremental_accept"}

    M._insert_block(
        proposed, placed, schedule, loads, problem["blocks"], assignments
    )
    candidate_solution = {"operations": M._build_operations(assignments)}
    default_result = M.check_feasibility(problem, candidate_solution)
    same_bay_ties = {
        int(value)
        for other_id, assignment in assignments.items()
        if other_id != block_id and assignment["bay_id"] == proposed["bay_id"]
        for value in (assignment["entry"], assignment["exit"])
    }
    tied_values = [
        value
        for value in (proposed["entry"], proposed["exit"])
        if int(value) in same_bay_ties
    ]
    affected = [
        str(int(value))
        for value in dict.fromkeys(tied_values)
        if len(candidate_solution["operations"].get(str(int(value)), [])) > 1
    ]
    row = {
        "block_id": block_id,
        "status": "incremental_reject",
        "old": old,
        "proposed": proposed,
        "default_result": default_result,
        "affected_times": affected,
        "incumbent_objective": incumbent["objective"],
    }
    if default_result.get("feasible"):
        row.update(
            {
                "recovered": True,
                "recovery_kind": "default_order_already_feasible",
                "recovered_result": default_result,
                "strict_improvement": (
                    default_result["objective"] < incumbent["objective"] - 1e-6
                ),
                "orders_checked": 1,
                "orders_total": 1,
                "default_present": True,
                "order_overrides": {
                    time_key: candidate_solution["operations"][time_key]
                    for time_key in affected
                },
            }
        )
        return row
    if default_result.get("stage") != 5 or not affected:
        row.update(
            {
                "recovered": False,
                "recovery_kind": "order_independent_rejection",
                "strict_improvement": False,
                "orders_checked": 0,
                "orders_total": 0,
                "default_present": True,
            }
        )
        return row
    recovered, recovered_solution, checked, total, default_present = _enumerate_orders(
        problem, candidate_solution, affected, max_orders
    )
    row.update(
        {
            "recovered": recovered is not None,
            "recovery_kind": (
                "alternative_legal_order" if recovered is not None else "none"
            ),
            "recovered_result": recovered,
            "strict_improvement": (
                recovered is not None
                and recovered["objective"] < incumbent["objective"] - 1e-6
            ),
            "orders_checked": checked,
            "orders_total": total,
            "default_present": default_present,
            "order_cap_hit": total > max_orders,
            "order_overrides": (
                {
                    time_key: recovered_solution["operations"][time_key]
                    for time_key in affected
                }
                if recovered_solution is not None
                else {}
            ),
        }
    )
    return row


def _instance(number: int, targets: int, budget: float, max_orders: int) -> dict:
    problem = O._load(number)
    solution, incumbent, elapsed = O._baseline(problem, budget)
    if not incumbent.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_capture",
            "capture": incumbent,
        }
    # The baseline may reuse mutable operation containers across later calls.
    # Freeze this captured state immediately so delayed artifact serialization
    # cannot observe mutations from another instance.
    parsed_assignments = M._parse_solution(problem, solution)[0]
    frozen_solution = {
        "operations": M._build_operations(parsed_assignments)
    }
    frozen_check = M.check_feasibility(problem, frozen_solution)
    if not frozen_check.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "canonical_capture_failure",
            "capture": frozen_check,
        }
    solution = copy.deepcopy(frozen_solution)
    incumbent = frozen_check
    assignments = M._parse_solution(problem, solution)[0]
    tardy = sorted(
        (
            block_id
            for block_id, assignment in assignments.items()
            if assignment["exit"] > problem["blocks"][block_id]["due_date"]
        ),
        key=lambda block_id: -(
            assignments[block_id]["exit"]
            - problem["blocks"][block_id]["due_date"]
        ),
    )[:targets]
    return {
        "instance": f"prob_{number}",
        "status": "ok",
        "capture_seconds": elapsed,
        "capture": incumbent,
        "capture_solution": solution,
        "targets": [
            _target(
                problem, copy.deepcopy(solution), incumbent, block_id, max_orders
            )
            for block_id in tardy
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--instances", default="1,5,13,21,26,31,38,40")
    parser.add_argument("--targets", type=int, default=15)
    parser.add_argument("--base-budget", type=float, default=60.0)
    parser.add_argument("--max-orders", type=int, default=100000)
    args = parser.parse_args()
    rows = [
        _instance(
            int(value), args.targets, args.base_budget, args.max_orders
        )
        for value in args.instances.split(",")
    ]
    targets = [
        target
        for row in rows
        if row["status"] == "ok"
        for target in row["targets"]
    ]
    rejected = [t for t in targets if t["status"] == "incremental_reject"]
    recovered = [t for t in rejected if t["recovered"]]
    strict = [t for t in recovered if t["strict_improvement"]]
    cap_hits = [t for t in rejected if t.get("order_cap_hit")]
    tool_valid = all(t.get("default_present", True) for t in rejected)
    result = {
        "hypothesis": (
            "legal same-time operation order recovers strict-improving "
            "production insertions rejected by the incremental checker"
        ),
        "instances": rows,
        "tool_valid": tool_valid,
        "targets_tested": len(targets),
        "incremental_rejections": len(rejected),
        "recoveries": len(recovered),
        "strict_improving_recoveries": len(strict),
        "order_cap_hits": len(cap_hits),
        "oracle_positive": tool_valid and len(strict) > 0,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "tool_valid": tool_valid,
                "targets_tested": len(targets),
                "incremental_rejections": len(rejected),
                "recoveries": len(recovered),
                "strict_improving_recoveries": len(strict),
                "order_cap_hits": len(cap_hits),
                "oracle_positive": result["oracle_positive"],
                "output": args.output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
