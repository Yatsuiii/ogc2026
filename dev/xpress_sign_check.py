#!/usr/bin/env python3
"""Validate the isolated raw-vs-official preference coefficient change in Xpress."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
from dataclasses import asdict


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

import xpress_phase15 as X  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402


def _load(number: int) -> dict:
    directory = "instances" if number <= 20 else "instances2"
    with open(os.path.join(ROOT, "dev", directory, f"prob_{number}.json")) as handle:
        return json.load(handle)


def _components(
    assignment: dict[int, int],
    overlaps: list[tuple[int, int, float]],
    blocks: list[dict],
    bay_weights: list[float],
) -> dict:
    loads = [0.0] * len(bay_weights)
    raw_preference = 0.0
    official_penalty = 0.0
    for block_id, bay_id in assignment.items():
        block = blocks[block_id]
        preferences = block["bay_preferences"]
        loads[bay_id] += block["workload"]
        raw_preference += preferences[bay_id]
        official_penalty += max(preferences) - preferences[bay_id]
    weighted = [bay_weights[j] * loads[j] for j in range(len(loads))]
    return {
        "conflict": sum(
            severity
            for i, k, severity in overlaps
            if assignment[i] == assignment[k]
        ),
        "load_range": max(weighted) - min(weighted),
        "raw_preference": raw_preference,
        "official_penalty": official_penalty,
    }


def _solve(problem: dict, blocks: list[dict], mode: str, seconds: float):
    weights = problem["weights"]
    bay_weights = M._bay_weights(problem["bays"])
    overlaps = M._conflict_overlaps(blocks)
    result = X.solve_raw_preference(
        problem,
        blocks,
        bay_weights,
        overlaps,
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=seconds,
        preference_mode=mode,
    )
    if result is None:
        raise RuntimeError(f"no Xpress solution for mode={mode}")
    return result, overlaps, bay_weights


def _tiny(number: int, block_count: int) -> dict:
    problem = _load(number)
    blocks = problem["blocks"][:block_count]
    weights = problem["weights"]
    bay_weights = M._bay_weights(problem["bays"])
    overlaps = M._conflict_overlaps(blocks)
    row = {"instance": f"prob_{number}", "blocks": block_count, "modes": {}}
    for mode in ("raw", "official"):
        exact, optima = X.exhaustive_raw_preference(
            problem,
            blocks,
            bay_weights,
            overlaps,
            weights["w1"],
            weights["w2"],
            weights["w3"],
            preference_mode=mode,
        )
        solved, _overlaps, _weights = _solve(problem, blocks, mode, 30.0)
        row["modes"][mode] = {
            "exact_objective": exact,
            "exact_optima": len(optima),
            "xpress": asdict(solved),
            "objective_match": abs(solved.objective - exact) <= 1e-6,
            "recompute_match": (
                abs(solved.objective - solved.recomputed_objective) <= 1e-6
            ),
            "assignment_is_exact_optimum": solved.assignment in optima,
        }
    return row


def _full(number: int, seconds: float) -> dict:
    problem = _load(number)
    blocks = problem["blocks"]
    row = {"instance": f"prob_{number}", "blocks": len(blocks), "modes": {}}
    assignments = {}
    for mode in ("raw", "official"):
        solved, overlaps, bay_weights = _solve(problem, blocks, mode, seconds)
        assignments[mode] = solved.assignment
        row["modes"][mode] = {
            "xpress": asdict(solved),
            "components": _components(
                solved.assignment, overlaps, blocks, bay_weights
            ),
        }
    row["changed_blocks"] = sum(
        assignments["raw"][i] != assignments["official"][i]
        for i in assignments["raw"]
    )
    return row


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: xpress_sign_check.py <output.json> [full_seconds=10]")
    output = sys.argv[1]
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    result = {
        "independent_variable": "preference coefficient: raw versus official penalty",
        "tiny": [_tiny(1, 7), _tiny(5, 6), _tiny(21, 6)],
        "full": [_full(1, seconds), _full(21, seconds), _full(38, seconds)],
    }
    official_repeat = _full(21, seconds)["modes"]["official"]["xpress"]
    first_official = result["full"][1]["modes"]["official"]["xpress"]
    result["official_repeat_prob21"] = official_repeat
    result["official_repeat_match"] = (
        first_official["assignment"] == official_repeat["assignment"]
        and abs(first_official["objective"] - official_repeat["objective"]) <= 1e-6
    )
    result["pass"] = (
        all(
            all(
                mode["objective_match"]
                and mode["recompute_match"]
                and mode["assignment_is_exact_optimum"]
                for mode in row["modes"].values()
            )
            for row in result["tiny"]
        )
        and result["official_repeat_match"]
    )
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "pass": result["pass"],
                "tiny": [
                    {
                        "instance": row["instance"],
                        "raw": row["modes"]["raw"]["objective_match"],
                        "official": row["modes"]["official"]["objective_match"],
                    }
                    for row in result["tiny"]
                ],
                "full_changed_blocks": {
                    row["instance"]: row["changed_blocks"] for row in result["full"]
                },
                "official_repeat_match": result["official_repeat_match"],
                "output": output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
