#!/usr/bin/env python3
"""Fixed-work engine test of a checked Xpress seed on prob_38."""

from __future__ import annotations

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
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

import xpress_phase15 as X  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

import xpress_hint_feasibility as H  # noqa: E402


def _engine(problem: dict, solution: dict, seconds: float) -> dict:
    M._base_packs.clear()
    M._blk_memo.clear()
    bays = [M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(
        problem, copy.deepcopy(solution)
    )
    before = M.check_feasibility(problem, solution)
    started = time.monotonic()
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
    return {
        "before": before,
        "after": M.check_feasibility(problem, candidate),
        "seconds": time.monotonic() - started,
        "solution": candidate,
    }


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "usage: xpress_seed_engine.py <output.json> "
            "[base_budget=60] [solve_seconds=10] [apply_seconds=5] "
            "[engine_seconds=120] [preference_mode=official]"
        )
    output = sys.argv[1]
    base_budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    solve_seconds = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0
    apply_seconds = float(sys.argv[4]) if len(sys.argv) > 4 else 5.0
    engine_seconds = float(sys.argv[5]) if len(sys.argv) > 5 else 120.0
    preference_mode = sys.argv[6] if len(sys.argv) > 6 else "official"
    if preference_mode not in {"raw", "official"}:
        raise ValueError(f"unknown preference mode: {preference_mode}")
    problem = H._load(38)
    base_solution, base_result, base_elapsed = H._baseline(problem, base_budget)
    if not base_result.get("feasible"):
        raise RuntimeError("baseline is infeasible")
    assignments = M._parse_solution(problem, base_solution)[0]
    warm = {block_id: row["bay_id"] for block_id, row in assignments.items()}
    weights = problem["weights"]
    mip = X.solve_raw_preference(
        problem,
        problem["blocks"],
        M._bay_weights(problem["bays"]),
        M._conflict_overlaps(problem["blocks"]),
        weights["w1"],
        weights["w2"],
        weights["w3"],
        time_limit=solve_seconds,
        warm_assign=warm,
        preference_mode=preference_mode,
    )
    if mip is None:
        raise RuntimeError("Xpress returned no incumbent")
    realized = H._apply(
        True, mip.assignment, problem, base_solution, apply_seconds
    )
    realized_result = realized["result"]
    adopted = (
        realized_result.get("feasible")
        and realized_result["objective"] < base_result["objective"] - 1e-6
    )
    seed_solution = realized["solution"] if adopted else base_solution
    baseline_arm = _engine(problem, base_solution, engine_seconds)
    xpress_arm = _engine(problem, seed_solution, engine_seconds)
    valid = (
        baseline_arm["after"].get("feasible")
        and xpress_arm["after"].get("feasible")
    )
    result = {
        "independent_variable": (
            f"engine start: baseline versus keep-best checked "
            f"{preference_mode}-preference Xpress seed"
        ),
        "preference_mode": preference_mode,
        "fixed_work": {
            "max_outer": 2,
            "slice_passes": 2,
            "plateau": False,
            "restarts": False,
        },
        "baseline_build_seconds": base_elapsed,
        "baseline": base_result,
        "realized": realized,
        "xpress_adopted_before_engine": adopted,
        "baseline_arm": baseline_arm,
        "xpress_arm": xpress_arm,
        "execution_valid": valid,
        "kill_gate_pass": (
            valid
            and xpress_arm["after"]["objective"]
            < baseline_arm["after"]["objective"] - 1e-6
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "adopted": adopted,
                "preference_mode": preference_mode,
                "baseline_before": base_result["objective"],
                "xpress_before": realized_result.get("objective"),
                "baseline_after": baseline_arm["after"].get("objective"),
                "xpress_after": xpress_arm["after"].get("objective"),
                "baseline_engine_seconds": baseline_arm["seconds"],
                "xpress_engine_seconds": xpress_arm["seconds"],
                "execution_valid": valid,
                "kill_gate_pass": result["kill_gate_pass"],
                "output": output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
