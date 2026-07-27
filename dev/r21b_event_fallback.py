#!/usr/bin/env python3
"""R2.1b fixed-work A/B for continuing after incremental-gate rejection.

The challenger changes no candidate or time domain. During `_reinsertion_sweep`
only, if production's selected placement fails `_incr_feasible_insert`, it tries
the same capped placements at every existing production event time and substitutes
the best comprehensively feasible assignment.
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
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

import timing_domain_oracle as O  # noqa: E402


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
    }


class EventFallback:
    def __init__(self):
        self.original_try = M._try_place_block
        self.original_incr = M._incr_feasible_insert
        self.original_sweep = M._reinsertion_sweep
        self.active = False
        self.last_context = {}
        self.stats = {
            "gate_rejections": 0,
            "fallback_calls": 0,
            "fallback_found": 0,
            "fallback_substitutions": 0,
        }

    def try_place(self, *args, **kwargs):
        result = self.original_try(*args, **kwargs)
        if self.active:
            block_id = args[0]
            self.last_context[block_id] = (args, kwargs)
        return result

    def incr(self, problem, bays, assignments, block_id, candidate):
        accepted = self.original_incr(
            problem, bays, assignments, block_id, candidate
        )
        if accepted or not self.active:
            return accepted
        self.stats["gate_rejections"] += 1
        context = self.last_context.get(block_id)
        if context is None:
            return False
        args, kwargs = context
        # The main reinsertion sweep is unrestricted. Do not broaden a restricted
        # caller if the wrapper is ever reused elsewhere.
        restrict_bay = kwargs.get("restrict_bay")
        if restrict_bay is not None:
            return False
        self.stats["fallback_calls"] += 1
        (
            _bid,
            _problem,
            context_bays,
            placed,
            schedule,
            loads,
            bay_weights,
            *_weights,
        ) = args
        # Prevent the oracle's incremental calls from recursively entering this
        # wrapper; they still execute the original comprehensive checker.
        self.active = False
        try:
            fallback, _score, _examined, _feasible = O._best_for_times(
                problem,
                context_bays,
                bay_weights,
                assignments,
                placed,
                schedule,
                loads,
                block_id,
                False,
            )
        finally:
            self.active = True
        if fallback is None:
            return False
        self.stats["fallback_found"] += 1
        candidate.clear()
        candidate.update(fallback)
        self.stats["fallback_substitutions"] += 1
        return True

    def sweep(self, *args, **kwargs):
        previous = self.active
        self.active = True
        try:
            return self.original_sweep(*args, **kwargs)
        finally:
            self.active = previous
            self.last_context.clear()

    def install(self):
        M._try_place_block = self.try_place
        M._incr_feasible_insert = self.incr
        M._reinsertion_sweep = self.sweep

    def uninstall(self):
        M._try_place_block = self.original_try
        M._incr_feasible_insert = self.original_incr
        M._reinsertion_sweep = self.original_sweep


def _instance(number: int, base_budget: float, engine_seconds: float) -> dict:
    problem = O._load(number)
    solution, capture, capture_seconds = O._baseline(problem, base_budget)
    if not capture.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_capture",
            "capture": capture,
        }
    control = _engine(problem, solution, engine_seconds)
    fallback = EventFallback()
    fallback.install()
    try:
        challenger = _engine(problem, solution, engine_seconds)
    finally:
        fallback.uninstall()
    return {
        "instance": f"prob_{number}",
        "status": "ok",
        "capture_seconds": capture_seconds,
        "control": control,
        "challenger": challenger,
        "fallback_stats": fallback.stats,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--instances", default="31,38,40")
    parser.add_argument("--base-budget", type=float, default=60.0)
    parser.add_argument("--engine-seconds", type=float, default=120.0)
    args = parser.parse_args()
    rows = [
        _instance(int(value), args.base_budget, args.engine_seconds)
        for value in args.instances.split(",")
    ]
    valid = all(
        row["status"] == "ok"
        and row["control"]["after"].get("feasible")
        and row["challenger"]["after"].get("feasible")
        for row in rows
    )
    wins = losses = ties = material_regressions = 0
    triggers = 0
    if valid:
        for row in rows:
            control = row["control"]["after"]["objective"]
            challenger = row["challenger"]["after"]["objective"]
            triggers += row["fallback_stats"]["fallback_substitutions"]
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
            "continuing within existing events/candidates after comprehensive-gate "
            "rejection improves fixed-work engine results"
        ),
        "fixed_work": {
            "max_outer": 2,
            "slice_passes": 2,
            "plateau": False,
            "restarts": False,
        },
        "instances": rows,
        "execution_valid": valid,
        "fallback_substitutions": triggers,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "material_regressions": material_regressions,
        "kill_gate_pass": (
            valid
            and triggers > 0
            and wins >= 2
            and material_regressions == 0
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "execution_valid": valid,
                "fallback_substitutions": triggers,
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
