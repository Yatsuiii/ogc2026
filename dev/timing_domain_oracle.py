#!/usr/bin/env python3
"""R2.1 oracle for entry times omitted by the production slot domain.

For each sampled tardy block, hold the captured state and production placement
candidate set fixed. Compare:
  actual  - `_try_place_block` followed by the engine's incremental gate;
  events  - every release/existing-exit time, each incrementally checked;
  integer - every integer time in the bounded schedule horizon.

This is diagnostic only. It does not alter or run a challenger solver.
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
os.environ["PYTHONHASHSEED"] = "0"
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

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
    return solution, M.check_feasibility(problem, solution), time.monotonic() - started


def _score(problem, bay_weights, loads, block_id, assignment):
    block = problem["blocks"][block_id]
    weights = problem["weights"]
    preferences = block["bay_preferences"]
    return M.bg._placement_score(
        max(0, assignment["exit"] - block["due_date"]),
        block["workload"],
        loads,
        assignment["bay_id"],
        max(preferences) - preferences[assignment["bay_id"]],
        bay_weights,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        assignment["y"]
        + M.bg._block_bbox(block, assignment["orient_idx"])[3],
    )


def _best_for_times(
    problem,
    bays,
    bay_weights,
    assignments,
    placed,
    schedule,
    loads,
    block_id,
    integer_domain,
):
    block = problem["blocks"][block_id]
    release = int(block["release_time"])
    duration = int(block["processing_time"])
    best = None
    best_score = float("inf")
    examined = 0
    feasible = 0
    for bay_id, bay in enumerate(bays):
        aabbs = [other.bounding_rect() for other in placed[bay_id]]
        event_times = sorted(
            {release}
            | {int(exit_time) for _, exit_time in schedule[bay_id] if exit_time > release}
        )
        horizon = max([release] + [int(exit_time) for _, exit_time in schedule[bay_id]])
        times = range(release, horizon + 1) if integer_domain else event_times
        for orient in range(len(block["shape"])):
            bbox = M.bg._block_bbox(block, orient)
            width, height = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if width > bay.width + 1e-6 or height > bay.height + 1e-6:
                continue
            candidates = M._gen_candidates(bay, placed[bay_id], aabbs, bbox)
            for x, y in candidates:
                candidate_block = M.Block(block_id, block, x, y, orient)
                if not bay.contains_block(candidate_block):
                    continue
                for entry in times:
                    examined += 1
                    candidate = {
                        "block_id": block_id,
                        "bay_id": bay_id,
                        "x": x,
                        "y": y,
                        "orient_idx": orient,
                        "entry": int(entry),
                        "exit": int(entry + duration),
                    }
                    if not M._incr_feasible_insert(
                        problem, bays, assignments, block_id, candidate
                    ):
                        continue
                    feasible += 1
                    score = _score(
                        problem, bay_weights, loads, block_id, candidate
                    )
                    if score < best_score:
                        best_score = score
                        best = candidate
                    # For a fixed placement, score is nondecreasing in entry.
                    break
    return best, best_score, examined, feasible


def _evaluate_insertion(
    problem, bays, assignments, placed, schedule, loads, block_id, candidate
):
    if candidate is None:
        return {"available": False}
    a = copy.deepcopy(assignments)
    p = copy.deepcopy(placed)
    s = copy.deepcopy(schedule)
    l = list(loads)
    M._insert_block(candidate, p, s, l, problem["blocks"], a)
    solution = {"operations": M._build_operations(a)}
    checked = M.check_feasibility(problem, solution)
    return {
        "available": True,
        "assignment": candidate,
        "checked": checked,
        "approx_objective": M._compute_objective_approx(
            problem, a, l, M._bay_weights(problem["bays"])
        ),
    }


def _target(problem, solution, block_id):
    bays = [
        M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])
    ]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(problem, solution)
    old = M._remove_block(
        block_id, assignments, placed, schedule, loads, problem["blocks"]
    )
    actual = M._try_place_block(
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
    if actual is not None and not M._incr_feasible_insert(
        problem, bays, assignments, block_id, actual
    ):
        actual = None
    events, event_score, event_examined, event_feasible = _best_for_times(
        problem,
        bays,
        bay_weights,
        assignments,
        placed,
        schedule,
        loads,
        block_id,
        False,
    )
    integer, integer_score, integer_examined, integer_feasible = _best_for_times(
        problem,
        bays,
        bay_weights,
        assignments,
        placed,
        schedule,
        loads,
        block_id,
        True,
    )
    actual_result = _evaluate_insertion(
        problem, bays, assignments, placed, schedule, loads, block_id, actual
    )
    event_result = _evaluate_insertion(
        problem, bays, assignments, placed, schedule, loads, block_id, events
    )
    integer_result = _evaluate_insertion(
        problem, bays, assignments, placed, schedule, loads, block_id, integer
    )
    integer_bay = integer["bay_id"] if integer is not None else None
    production_times = {
        int(problem["blocks"][block_id]["release_time"])
    } | (
        {
            int(exit_time)
            for _, exit_time in schedule[integer_bay]
            if exit_time > problem["blocks"][block_id]["release_time"]
        }
        if integer_bay is not None
        else set()
    )
    return {
        "block_id": block_id,
        "old": old,
        "tardiness": max(
            0, old["exit"] - problem["blocks"][block_id]["due_date"]
        ),
        "actual": actual_result,
        "events": event_result,
        "integer": integer_result,
        "event_score": event_score,
        "integer_score": integer_score,
        "event_examined": event_examined,
        "integer_examined": integer_examined,
        "event_feasible_placements": event_feasible,
        "integer_feasible_placements": integer_feasible,
        "integer_uses_nonproduction_time": (
            integer is not None and integer["entry"] not in production_times
        ),
    }


def _instance(number: int, targets: int, budget: float):
    problem = _load(number)
    solution, checked, elapsed = _baseline(problem, budget)
    if not checked.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_capture",
            "capture": checked,
        }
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
        "capture": checked,
        "targets": [_target(problem, solution, block_id) for block_id in tardy],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--instances", default="1,21,38")
    parser.add_argument("--targets", type=int, default=5)
    parser.add_argument("--base-budget", type=float, default=60.0)
    args = parser.parse_args()
    rows = [
        _instance(int(value), args.targets, args.base_budget)
        for value in args.instances.split(",")
    ]
    all_targets = [
        target
        for row in rows
        if row["status"] == "ok"
        for target in row["targets"]
    ]
    valid = all(
        result["checked"].get("feasible")
        for target in all_targets
        for result in (target["actual"], target["events"], target["integer"])
        if result["available"]
    )
    non_event_better = 0
    for target in all_targets:
        integer = target["integer"]
        events = target["events"]
        if (
            target["integer_uses_nonproduction_time"]
            and integer["available"]
            and (
                not events["available"]
                or integer["checked"]["objective"]
                < events["checked"]["objective"] - 1e-6
            )
        ):
            non_event_better += 1
    result = {
        "hypothesis": (
            "omitted integer entry times contain fully feasible strict improvements "
            "within the production placement domain"
        ),
        "instances": rows,
        "tool_valid": valid,
        "targets_tested": len(all_targets),
        "non_event_better": non_event_better,
        "oracle_positive": valid and non_event_better > 0,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "tool_valid": valid,
                "targets_tested": len(all_targets),
                "non_event_better": non_event_better,
                "oracle_positive": result["oracle_positive"],
                "output": args.output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
