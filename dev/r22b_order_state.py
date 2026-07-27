#!/usr/bin/env python3
"""R2.2b fixed-work replay of order-sensitive oracle moves.

The challenger starts from the strict-improving R2.2 assignment and carries only
the recovered tied-timestamp order as serializer metadata. Metadata is pruned
when operations move away and unlisted operations retain deterministic order.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["OGC_RESTARTS"] = "0"
os.environ["OGC_MAX_OUTER"] = "2"
os.environ["OGC_SLICE_PASSES"] = "2"
os.environ["OGC_PLATEAU"] = "0"
os.environ["PYTHONHASHSEED"] = "0"
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402


class OrderedSerializer:
    def __init__(self, overrides: dict[str, list[dict]]):
        self.original = M._build_operations
        self.order_keys = {
            time_key: [
                (operation["type"], operation["block_id"])
                for operation in operations
            ]
            for time_key, operations in overrides.items()
        }
        self.calls = 0

    def build(self, assignments: dict) -> dict:
        self.calls += 1
        operations = self.original(assignments)
        for time_key, desired in self.order_keys.items():
            current = operations.get(time_key)
            if not current:
                continue
            by_key = {
                (operation["type"], operation["block_id"]): operation
                for operation in current
            }
            ordered = []
            used = set()
            for key in desired:
                operation = by_key.get(key)
                if operation is not None:
                    ordered.append(operation)
                    used.add(key)
            remaining = [
                operation
                for operation in current
                if (operation["type"], operation["block_id"]) not in used
            ]
            # Preserve the mandatory global type partition even if operations
            # moved into this timestamp after the override was captured.
            exits = [operation for operation in ordered if operation["type"] == "EXIT"]
            exits += [
                operation for operation in remaining if operation["type"] == "EXIT"
            ]
            entries = [
                operation for operation in ordered if operation["type"] == "ENTRY"
            ]
            entries += [
                operation for operation in remaining if operation["type"] == "ENTRY"
            ]
            operations[time_key] = exits + entries
        return operations

    def final_activity(self, solution: dict) -> dict:
        result = {}
        for time_key, desired in self.order_keys.items():
            current = solution["operations"].get(time_key, [])
            current_keys = [
                (operation["type"], operation["block_id"])
                for operation in current
            ]
            result[time_key] = {
                "saved_operations_remaining": sum(
                    key in current_keys for key in desired
                ),
                "saved_operations_total": len(desired),
                "current_order": current_keys,
            }
        return result


def _engine(
    problem: dict,
    solution: dict,
    seconds: float,
    serializer: OrderedSerializer | None = None,
) -> dict:
    M._base_packs.clear()
    M._blk_memo.clear()
    bays = [M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(
        problem, copy.deepcopy(solution)
    )
    before = M.check_feasibility(problem, solution)
    if serializer is not None:
        M._build_operations = serializer.build
    started = time.monotonic()
    try:
        candidate, _approx = M._reinsertion_engine(
            problem,
            bays,
            problem["blocks"],
            bay_weights,
            weights["w1"],
            weights["w2"],
            weights["w3"],
            assignments,
            placed,
            schedule,
            loads,
            before["objective"],
            started + seconds,
        )
    finally:
        if serializer is not None:
            M._build_operations = serializer.original
    after = M.check_feasibility(problem, candidate)
    return {
        "before": before,
        "after": after,
        "seconds": time.monotonic() - started,
        "solution": candidate,
        "serializer_calls": serializer.calls if serializer is not None else 0,
        "final_override_activity": (
            serializer.final_activity(candidate) if serializer is not None else {}
        ),
    }


def _problem(number: int) -> dict:
    directory = "instances" if number <= 20 else "instances2"
    with open(os.path.join(ROOT, "dev", directory, f"prob_{number}.json")) as handle:
        return json.load(handle)


def _numeric_time_order(solution: dict) -> dict:
    """Restore the operation-map insertion order used by live solver output.

    JSON artifacts are dumped with ``sort_keys=True``, which lexicographically
    reorders time keys. The official checker reconstructs EXIT data in iteration
    order, so artifact replay must restore numeric chronology.
    """
    operations = solution["operations"]
    return {
        "operations": {
            time_key: operations[time_key]
            for time_key in sorted(operations, key=int)
        }
    }


def _recovered_solution(problem, capture_solution, target, serializer):
    capture_solution = _numeric_time_order(copy.deepcopy(capture_solution))
    assignments, placed, schedule, loads = M._parse_solution(
        problem, capture_solution
    )
    M._remove_block(
        target["block_id"], assignments, placed, schedule, loads, problem["blocks"]
    )
    M._insert_block(
        target["proposed"],
        placed,
        schedule,
        loads,
        problem["blocks"],
        assignments,
    )
    default_solution = {"operations": serializer.original(assignments)}
    ordered_solution = {"operations": serializer.build(assignments)}
    return (
        default_solution,
        ordered_solution,
        M.check_feasibility(problem, default_solution),
        M.check_feasibility(problem, ordered_solution),
    )


def _case(instance_row: dict, target: dict, engine_seconds: float) -> dict:
    number = int(instance_row["instance"].split("_")[1])
    problem = _problem(number)
    capture_solution = _numeric_time_order(
        copy.deepcopy(instance_row["capture_solution"])
    )
    serializer = OrderedSerializer(target["order_overrides"])
    default, ordered, default_check, ordered_check = _recovered_solution(
        problem, capture_solution, target, serializer
    )
    if default_check.get("feasible") or not ordered_check.get("feasible"):
        return {
            "instance": instance_row["instance"],
            "block_id": target["block_id"],
            "status": "precondition_failure",
            "default_check": default_check,
            "ordered_check": ordered_check,
        }
    control = _engine(problem, capture_solution, engine_seconds)
    challenger = _engine(problem, ordered, engine_seconds, serializer)
    return {
        "instance": instance_row["instance"],
        "block_id": target["block_id"],
        "status": "ok",
        "default_check": default_check,
        "ordered_check": ordered_check,
        "control": control,
        "challenger": challenger,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("capture_artifact")
    parser.add_argument("output")
    parser.add_argument("--engine-seconds", type=float, default=120.0)
    args = parser.parse_args()
    with open(args.capture_artifact) as handle:
        captures = json.load(handle)
    cases = []
    for instance_row in captures["instances"]:
        for target in instance_row.get("targets", []):
            if target.get("strict_improvement"):
                cases.append(_case(instance_row, target, args.engine_seconds))
    valid = all(
        case["status"] == "ok"
        and case["control"]["after"].get("feasible")
        and case["challenger"]["after"].get("feasible")
        for case in cases
    )
    wins = losses = ties = material_regressions = 0
    if valid:
        for case in cases:
            control = case["control"]["after"]["objective"]
            challenger = case["challenger"]["after"]["objective"]
            if challenger < control - 1e-6:
                wins += 1
            elif control < challenger - 1e-6:
                losses += 1
                if challenger > 1.01 * control:
                    material_regressions += 1
            else:
                ties += 1
    result = {
        "hypothesis": (
            "minimal tied-timestamp order metadata preserves an oracle recovery "
            "through fixed engine work"
        ),
        "capture_artifact": args.capture_artifact,
        "fixed_work": {
            "max_outer": 2,
            "slice_passes": 2,
            "plateau": False,
            "restarts": False,
        },
        "cases": cases,
        "execution_valid": valid,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "material_regressions": material_regressions,
        "kill_gate_pass": (
            valid
            and wins >= 1
            and material_regressions == 0
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "cases": len(cases),
                "execution_valid": valid,
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "material_regressions": material_regressions,
                "kill_gate_pass": result["kill_gate_pass"],
                "output": args.output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
