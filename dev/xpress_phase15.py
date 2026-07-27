#!/usr/bin/env python3
"""Faithful Xpress port of v39 Phase-1.5 with the CURRENT raw-preference objective.

This module intentionally preserves the known preference-sign defect. Its purpose
is to validate the solver-backend port before a separate experiment changes that
single coefficient family.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import itertools
import json
import math
import os
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LICENSE = "/home/Yatsuiii/Documents/xpauth(9.9).xpr"
_XP_INITIALIZED = False


@dataclass
class SolveResult:
    assignment: dict[int, int]
    objective: float
    recomputed_objective: float
    best_bound: float | None
    solve_status: int | None
    solution_status: int | None
    solutions: int
    rows: int
    columns: int
    seconds: float


def _xpress():
    global _XP_INITIALIZED
    import xpress as xp

    if not _XP_INITIALIZED:
        license_path = os.environ.get("OGC_XPRESS_LICENSE", DEFAULT_LICENSE)
        if not os.path.exists(license_path):
            raise FileNotFoundError(
                f"full Xpress license not found: {license_path}; "
                "set OGC_XPRESS_LICENSE"
            )
        xp.init(license_path)
        _XP_INITIALIZED = True
    return xp


def modeled_objective(
    assignment: dict[int, int],
    overlaps: list[tuple[int, int, float]],
    blocks_data: list[dict],
    bay_weights: list[float],
    w1: float,
    w2: float,
    w3: float,
    preference_mode: str = "raw",
) -> float:
    """Independently evaluate one Phase-1.5 preference coefficient mode."""
    if preference_mode not in {"raw", "official"}:
        raise ValueError(f"unknown preference mode: {preference_mode}")
    n_bays = len(bay_weights)
    loads = [0.0] * n_bays
    preference_term = 0.0
    for block_id, bay_id in assignment.items():
        loads[bay_id] += blocks_data[block_id]["workload"]
        preferences = blocks_data[block_id]["bay_preferences"]
        chosen = preferences[bay_id]
        preference_term += (
            chosen if preference_mode == "raw" else max(preferences) - chosen
        )
    weighted = [bay_weights[j] * loads[j] for j in range(n_bays)]
    load_range = max(weighted) - min(weighted) if weighted else 0.0
    conflict = sum(
        severity
        for block_i, block_k, severity in overlaps
        if assignment[block_i] == assignment[block_k]
    )
    return w1 * conflict + w2 * load_range + w3 * preference_term


def solve_raw_preference(
    prob_info: dict,
    blocks_data: list[dict],
    bay_weights: list[float],
    overlaps: list[tuple[int, int, float]],
    w1: float,
    w2: float,
    w3: float,
    time_limit: float,
    warm_assign: dict[int, int] | None = None,
    preference_mode: str = "raw",
) -> SolveResult | None:
    """Solve the v39 Phase-1.5 formulation with Xpress.

    No fit constraints are added, matching v39. The preference term is the raw
    chosen score by default. ``official`` changes only that coefficient family.
    """
    if preference_mode not in {"raw", "official"}:
        raise ValueError(f"unknown preference mode: {preference_mode}")
    xp = _xpress()
    n_bays = len(prob_info["bays"])
    n_blocks = len(blocks_data)

    problem = xp.problem()
    problem.controls.outputlog = 0
    problem.controls.threads = 1
    problem.controls.maxtime = -max(1, int(math.ceil(time_limit)))
    problem.controls.miprelstop = 0.02

    x = {
        (i, j): problem.addVariable(vartype=xp.binary, name=f"x_{i}_{j}")
        for i in range(n_blocks)
        for j in range(n_bays)
    }
    z = {
        pair_id: problem.addVariable(
            lb=0.0, ub=1.0, vartype=xp.continuous, name=f"z_{pair_id}"
        )
        for pair_id in range(len(overlaps))
    }
    load = [
        problem.addVariable(lb=0.0, name=f"load_{j}") for j in range(n_bays)
    ]
    z2_high = problem.addVariable(lb=0.0, name="Z2hi")
    z2_low = problem.addVariable(lb=0.0, name="Z2lo")

    for i in range(n_blocks):
        problem.addConstraint(xp.Sum(x[i, j] for j in range(n_bays)) == 1)
    for j in range(n_bays):
        problem.addConstraint(
            load[j]
            == xp.Sum(
                x[i, j] * blocks_data[i]["workload"] for i in range(n_blocks)
            )
        )
        problem.addConstraint(z2_high >= bay_weights[j] * load[j])
        problem.addConstraint(z2_low <= bay_weights[j] * load[j])
    for pair_id, (block_i, block_k, _severity) in enumerate(overlaps):
        for j in range(n_bays):
            problem.addConstraint(
                z[pair_id] >= x[block_i, j] + x[block_k, j] - 1
            )

    objective = (
        xp.Sum(
            w1 * severity * z[pair_id]
            for pair_id, (_i, _k, severity) in enumerate(overlaps)
        )
        + w2 * (z2_high - z2_low)
        + w3
        * xp.Sum(
            x[i, j]
            * (
                blocks_data[i]["bay_preferences"][j]
                if preference_mode == "raw"
                else max(blocks_data[i]["bay_preferences"])
                - blocks_data[i]["bay_preferences"][j]
            )
            for i in range(n_blocks)
            for j in range(n_bays)
        )
    )
    problem.setObjective(objective, sense=xp.minimize)

    if warm_assign:
        warm_variables = []
        warm_values = []
        for i, bay_id in warm_assign.items():
            for j in range(n_bays):
                warm_variables.append(x[i, j])
                warm_values.append(1.0 if j == bay_id else 0.0)
        problem.addMipSol(warm_values, warm_variables, name="v39_warm")

    started = time.monotonic()
    problem.mipOptimize()
    seconds = time.monotonic() - started
    solutions = int(problem.attributes.mipsols)
    if solutions == 0:
        return None

    assignment = {
        i: max(
            range(n_bays),
            key=lambda j: float(problem.getSolution(x[i, j])),
        )
        for i in range(n_blocks)
    }
    recomputed = modeled_objective(
        assignment,
        overlaps,
        blocks_data,
        bay_weights,
        w1,
        w2,
        w3,
        preference_mode=preference_mode,
    )
    return SolveResult(
        assignment=assignment,
        objective=float(problem.attributes.mipobjval),
        recomputed_objective=float(recomputed),
        best_bound=(
            float(problem.attributes.bestbound)
            if problem.attributes.bestbound is not None
            else None
        ),
        solve_status=getattr(problem.attributes, "solvestatus", None),
        solution_status=getattr(problem.attributes, "solstatus", None),
        solutions=solutions,
        rows=int(problem.attributes.rows),
        columns=int(problem.attributes.cols),
        seconds=seconds,
    )


def exhaustive_raw_preference(
    prob_info: dict,
    blocks_data: list[dict],
    bay_weights: list[float],
    overlaps: list[tuple[int, int, float]],
    w1: float,
    w2: float,
    w3: float,
    preference_mode: str = "raw",
) -> tuple[float, list[dict[int, int]]]:
    """Exact enumeration for tiny coefficient-validation models."""
    n_bays = len(prob_info["bays"])
    best = float("inf")
    assignments = []
    for choices in itertools.product(range(n_bays), repeat=len(blocks_data)):
        assignment = dict(enumerate(choices))
        value = modeled_objective(
            assignment,
            overlaps,
            blocks_data,
            bay_weights,
            w1,
            w2,
            w3,
            preference_mode=preference_mode,
        )
        if value < best - 1e-8:
            best = value
            assignments = [assignment]
        elif abs(value - best) <= 1e-8:
            assignments.append(assignment)
    return best, assignments


def _load_v39():
    submission = os.path.join(ROOT, "archive/submissions/submission_v39")
    sys.path.insert(0, submission)
    with contextlib.redirect_stdout(io.StringIO()):
        import myalgorithm as model
    return model


def _load_problem(number: int) -> dict:
    directory = "instances" if number <= 20 else "instances2"
    path = os.path.join(ROOT, "dev", directory, f"prob_{number}.json")
    with open(path) as handle:
        return json.load(handle)


def _tiny_validation(model, number: int, block_count: int) -> dict[str, Any]:
    problem = _load_problem(number)
    blocks = problem["blocks"][:block_count]
    weights = problem["weights"]
    bay_weights = model._bay_weights(problem["bays"])
    overlaps = model._conflict_overlaps(blocks)
    exact_objective, exact_assignments = exhaustive_raw_preference(
        problem,
        blocks,
        bay_weights,
        overlaps,
        weights["w1"],
        weights["w2"],
        weights["w3"],
    )
    solved = solve_raw_preference(
        problem,
        blocks,
        bay_weights,
        overlaps,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=30.0,
    )
    if solved is None:
        raise RuntimeError(f"Xpress returned no tiny solution for prob_{number}")
    return {
        "instance": f"prob_{number}",
        "blocks": block_count,
        "bays": len(problem["bays"]),
        "enumerated_assignments": len(problem["bays"]) ** block_count,
        "exact_objective": exact_objective,
        "exact_optima": len(exact_assignments),
        "xpress": asdict(solved),
        "objective_match": abs(solved.objective - exact_objective) <= 1e-6,
        "recompute_match": (
            abs(solved.objective - solved.recomputed_objective) <= 1e-6
        ),
        "assignment_is_exact_optimum": solved.assignment in exact_assignments,
    }


def _full_validation(model, number: int, time_limit: float) -> dict[str, Any]:
    problem = _load_problem(number)
    blocks = problem["blocks"]
    weights = problem["weights"]
    bay_weights = model._bay_weights(problem["bays"])
    overlaps = model._conflict_overlaps(blocks)
    solved = solve_raw_preference(
        problem,
        blocks,
        bay_weights,
        overlaps,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=time_limit,
    )
    if solved is None:
        raise RuntimeError(f"Xpress returned no full solution for prob_{number}")
    return {
        "instance": f"prob_{number}",
        "blocks": len(blocks),
        "bays": len(problem["bays"]),
        "overlap_pairs": len(overlaps),
        "xpress": asdict(solved),
        "recompute_match": (
            abs(solved.objective - solved.recomputed_objective)
            <= 1e-6 * max(1.0, abs(solved.objective))
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--full-time", type=float, default=10.0)
    args = parser.parse_args()

    model = _load_v39()
    result = {
        "license": os.environ.get("OGC_XPRESS_LICENSE", DEFAULT_LICENSE),
        "objective_mode": "raw_preference_v39",
        "tiny": [
            _tiny_validation(model, 1, 7),
            _tiny_validation(model, 5, 6),
            _tiny_validation(model, 21, 6),
        ],
        "full": [
            _full_validation(model, 1, args.full_time),
            _full_validation(model, 21, args.full_time),
            _full_validation(model, 38, args.full_time),
        ],
    }

    # Determinism check: solve prob_21 full model a second time in the same process.
    repeated = _full_validation(model, 21, args.full_time)
    result["repeat_prob_21"] = repeated
    first = result["full"][1]["xpress"]
    second = repeated["xpress"]
    result["repeat_assignment_match"] = (
        first["assignment"] == second["assignment"]
    )
    result["repeat_objective_match"] = abs(
        first["objective"] - second["objective"]
    ) <= 1e-6

    result["pass"] = (
        all(
            row["objective_match"]
            and row["recompute_match"]
            and row["assignment_is_exact_optimum"]
            for row in result["tiny"]
        )
        and all(row["recompute_match"] for row in result["full"])
        and result["repeat_assignment_match"]
        and result["repeat_objective_match"]
    )

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "pass": result["pass"],
                "tiny": [
                    {
                        "instance": row["instance"],
                        "objective_match": row["objective_match"],
                        "recompute_match": row["recompute_match"],
                    }
                    for row in result["tiny"]
                ],
                "full": [
                    {
                        "instance": row["instance"],
                        "blocks": row["blocks"],
                        "rows": row["xpress"]["rows"],
                        "columns": row["xpress"]["columns"],
                        "seconds": row["xpress"]["seconds"],
                        "recompute_match": row["recompute_match"],
                    }
                    for row in result["full"]
                ],
                "repeat_assignment_match": result["repeat_assignment_match"],
                "output": args.output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
