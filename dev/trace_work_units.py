#!/usr/bin/env python3
"""Trace actual engine work units and Phase-4 restart decisions.

This is a diagnostic harness, not a solver variant. It monkey-patches an imported
submission in memory and does not modify production source.

Usage:
    PYTHONHASHSEED=0 python3 dev/trace_work_units.py \
        archive/submissions/submission_v39 dev/instances2/prob_26.json /tmp/trace26.json 180 \
        --max-outer 3 --max-restarts 4

Use --no-trace for the matched control run. Configuration options are applied to
the environment before importing myalgorithm, unlike the retired convergence
probe that changed OGC_MAX_OUTER after import.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import inspect
import io
import json
import os
import sys
import time
from typing import Any, Callable


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("submission")
    parser.add_argument("instance")
    parser.add_argument("output")
    parser.add_argument("timelimit", nargs="?", type=float, default=300.0)
    parser.add_argument(
        "--engine-only-input",
        help=(
            "Run only _reinsertion_engine from a fixed solution. Accepts either a "
            "plain solution JSON or a prior trace JSON containing a 'solution' field."
        ),
    )
    parser.add_argument("--max-outer", type=int)
    parser.add_argument("--max-restarts", type=int)
    parser.add_argument("--no-trace", action="store_true")
    parser.add_argument(
        "--disable-commercial",
        action="store_true",
        help="Disable Gurobi only; useful for matched local controls.",
    )
    parser.add_argument(
        "--disable-tail",
        action="store_true",
        help="Disable CP-SAT, CP retiming, and cross-bay tail phases.",
    )
    parser.add_argument(
        "--disable-restarts",
        action="store_true",
        help="Disable Phase-4 restarts.",
    )
    return parser.parse_args()


ARGS = _parse_args()

# These module constants are read at import time. Apply requested controls first.
if ARGS.max_outer is not None:
    os.environ["OGC_MAX_OUTER"] = str(ARGS.max_outer)
if ARGS.max_restarts is not None:
    os.environ["OGC_MAX_RESTARTS"] = str(ARGS.max_restarts)
if ARGS.disable_commercial:
    os.environ["OGC_GUROBI"] = "0"
if ARGS.disable_tail:
    os.environ["OGC_CPSAT"] = "0"
    os.environ["OGC_CP_RETIME"] = "0"
    os.environ["OGC_XBAY"] = "0"
if ARGS.disable_restarts:
    os.environ["OGC_RESTARTS"] = "0"

sys.path.insert(0, os.path.abspath(ARGS.submission))
import myalgorithm as M  # noqa: E402


TRACE: dict[str, list[dict[str, Any]]] = {
    "phases": [],
    "engine_sweeps": [],
    "engine_outers": [],
    "restart_decisions": [],
    "restart_variants": [],
}
T0 = 0.0
PHASE_STACK: list[str] = []
ENGINE_STACK: list[dict[str, Any]] = []
COUNTERS = {"phase": 0, "engine": 0}


def _rel_time() -> float:
    return time.monotonic() - T0


def _bound(function: Callable, args: tuple, kwargs: dict) -> dict[str, Any]:
    """Return bound arguments without applying defaults that were not supplied."""
    return dict(inspect.signature(function).bind_partial(*args, **kwargs).arguments)


def _phase_wrapper(name: str, function: Callable) -> Callable:
    """Record one phase interval while preserving the wrapped return contract."""

    def wrapped(*args, **kwargs):
        COUNTERS["phase"] += 1
        phase_id = f"{name}:{COUNTERS['phase']}"
        parent = PHASE_STACK[-1] if PHASE_STACK else None
        start = _rel_time()
        PHASE_STACK.append(phase_id)
        status = "ok"
        try:
            return function(*args, **kwargs)
        except BaseException:
            status = "error"
            raise
        finally:
            end = _rel_time()
            popped = PHASE_STACK.pop()
            if popped != phase_id:
                raise RuntimeError(
                    f"trace phase stack corrupted: expected {phase_id}, got {popped}"
                )
            TRACE["phases"].append(
                {
                    "phase_id": phase_id,
                    "name": name,
                    "parent": parent,
                    "start_s": round(start, 6),
                    "end_s": round(end, 6),
                    "duration_s": round(end - start, 6),
                    "status": status,
                }
            )

    wrapped.__name__ = getattr(function, "__name__", f"traced_{name}")
    wrapped.__doc__ = getattr(function, "__doc__", None)
    return wrapped


def _install_trace() -> None:
    required = (
        "_reinsertion_sweep",
        "_post_sweep_passes",
        "_engine_phase",
        "_restart_variant",
        "_skip_rebuild",
        "_phase1_base",
        "_phase_gurobi",
        "_reinsertion_engine",
        "_phase_restarts",
        "_tail_phases",
        "_phase_cp_retime",
        "_phase_cpsat",
        "_phase_xbay",
    )
    missing = [name for name in required if not hasattr(M, name)]
    if missing:
        raise RuntimeError(f"submission lacks trace boundaries: {missing}")

    original_sweep = M._reinsertion_sweep
    original_post = M._post_sweep_passes
    original_engine_phase = M._engine_phase
    original_restart_variant = M._restart_variant
    original_skip_rebuild = M._skip_rebuild

    def traced_sweep(*args, **kwargs):
        values = _bound(original_sweep, args, kwargs)
        ctx = ENGINE_STACK[-1] if ENGINE_STACK else None
        start = _rel_time()
        before = float(values["best_obj"])
        result = original_sweep(*args, **kwargs)
        end = _rel_time()
        after, accepted = result
        outer = None
        engine_id = None
        if ctx is not None:
            ctx["outer"] += 1
            outer = ctx["outer"]
            engine_id = ctx["engine_id"]
            ctx["current"] = {
                "outer": outer,
                "before": before,
                "after_sweep": float(after),
                "accepted": int(accepted),
                "start_s": start,
            }
        TRACE["engine_sweeps"].append(
            {
                "engine_id": engine_id,
                "outer": outer,
                "start_s": round(start, 6),
                "end_s": round(end, 6),
                "duration_s": round(end - start, 6),
                "objective_before": before,
                "objective_after": float(after),
                "accepted": int(accepted),
                "sweep_break": bool(values.get("sweep_break", True)),
                "max_passes": int(values.get("max_passes", 200)),
            }
        )
        return result

    def traced_post(*args, **kwargs):
        values = _bound(original_post, args, kwargs)
        ctx = ENGINE_STACK[-1] if ENGINE_STACK else None
        result = original_post(*args, **kwargs)
        end = _rel_time()
        current = ctx.get("current") if ctx is not None else None
        TRACE["engine_outers"].append(
            {
                "engine_id": ctx["engine_id"] if ctx is not None else None,
                "outer": current["outer"] if current is not None else None,
                "start_s": (
                    round(current["start_s"], 6) if current is not None else None
                ),
                "end_s": round(end, 6),
                "duration_s": (
                    round(end - current["start_s"], 6)
                    if current is not None
                    else None
                ),
                "objective_before": (
                    current["before"]
                    if current is not None
                    else float(values["best_obj"])
                ),
                "objective_after_sweep": (
                    current["after_sweep"] if current is not None else None
                ),
                "objective_after_outer": float(result),
                "accepted_in_sweep": (
                    current["accepted"] if current is not None else None
                ),
                "rebal_inloop": bool(values["rebal_inloop"]),
            }
        )
        if ctx is not None:
            ctx["current"] = None
        return result

    def traced_engine_phase(*args, **kwargs):
        values = _bound(original_engine_phase, args, kwargs)
        COUNTERS["engine"] += 1
        engine_id = COUNTERS["engine"]
        ctx = {
            "engine_id": engine_id,
            "outer": 0,
            "current": None,
            "sweep_break": bool(values["sweep_break"]),
            "rebal_inloop": bool(values["rebal_inloop"]),
        }
        ENGINE_STACK.append(ctx)
        try:
            return original_engine_phase(*args, **kwargs)
        finally:
            popped = ENGINE_STACK.pop()
            if popped is not ctx:
                raise RuntimeError("trace engine stack corrupted")

    def traced_skip_rebuild(*args, **kwargs):
        values = _bound(original_skip_rebuild, args, kwargs)
        result = original_skip_rebuild(*args, **kwargs)
        TRACE["restart_decisions"].append(
            {
                "time_s": round(_rel_time(), 6),
                "cur": int(values["cur"]),
                "baseline_cost_s": float(values["baseline_cost"]),
                "remaining_s": float(values["remaining"]),
                "skipped": bool(result),
            }
        )
        return result

    def traced_restart_variant(*args, **kwargs):
        values = _bound(original_restart_variant, args, kwargs)
        start = _rel_time()
        status = "ok"
        result = None
        try:
            result = original_restart_variant(*args, **kwargs)
            return result
        except BaseException:
            status = "error"
            raise
        finally:
            end = _rel_time()
            feasible = None
            candidate_objective = None
            if result is None and status == "ok":
                status = "none"
            elif result is not None:
                rc = result[1]
                feasible = bool(rc.get("feasible"))
                candidate_objective = rc.get("objective")
            TRACE["restart_variants"].append(
                {
                    "cur": int(values["cur"]),
                    "start_s": round(start, 6),
                    "end_s": round(end, 6),
                    "duration_s": round(end - start, 6),
                    "status": status,
                    "feasible": feasible,
                    "candidate_objective": candidate_objective,
                }
            )

    M._reinsertion_sweep = traced_sweep
    M._post_sweep_passes = traced_post
    M._engine_phase = traced_engine_phase
    M._restart_variant = traced_restart_variant
    M._skip_rebuild = traced_skip_rebuild

    # Phase wrappers are installed after the work-unit wrappers. Nested phase
    # intervals retain parent ids, allowing top-level timing to be separated
    # from engine calls made inside Phase 4.
    for function_name in (
        "_phase1_base",
        "_phase_gurobi",
        "_reinsertion_engine",
        "_phase_restarts",
        "_tail_phases",
        "_phase_cp_retime",
        "_phase_cpsat",
        "_phase_xbay",
    ):
        setattr(
            M,
            function_name,
            _phase_wrapper(function_name.removeprefix("_"), getattr(M, function_name)),
        )


def _solution_hash(solution: dict) -> str:
    payload = json.dumps(solution, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def _chronological_solution(solution: dict) -> dict:
    """Restore integer-time insertion order after loading a sort_keys JSON artifact."""
    operations = solution.get("operations", {})
    return {
        **solution,
        "operations": {
            time_key: operations[time_key]
            for time_key in sorted(operations, key=lambda value: int(value))
        },
    }


def _timing_summary(total_s: float) -> dict[str, Any]:
    top = [p for p in TRACE["phases"] if p["parent"] is None]
    top_seconds = sum(p["duration_s"] for p in top)
    # Top-level phase intervals are sequential in this solver. Keep a defensive
    # overlap calculation so the diagnostic exposes a broken assumption.
    intervals = sorted((p["start_s"], p["end_s"]) for p in top)
    union = 0.0
    overlap = 0.0
    if intervals:
        start, end = intervals[0]
        summed = end - start
        for next_start, next_end in intervals[1:]:
            summed += next_end - next_start
            if next_start <= end:
                overlap += max(0.0, min(end, next_end) - next_start)
                end = max(end, next_end)
            else:
                union += end - start
                start, end = next_start, next_end
        union += end - start
    else:
        summed = 0.0
    return {
        "total_s": round(total_s, 6),
        "top_level_phase_s": round(top_seconds, 6),
        "top_level_union_s": round(union, 6),
        "top_level_overlap_s": round(overlap, 6),
        "unattributed_s": round(max(0.0, total_s - union), 6),
        "accounted_fraction": round(union / total_s, 6) if total_s > 0 else 0.0,
        "sum_minus_union_s": round(summed - union, 6),
    }


def main() -> None:
    global T0
    with open(ARGS.instance) as handle:
        problem = json.load(handle)

    if not ARGS.no_trace:
        _install_trace()

    T0 = time.monotonic()
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        if ARGS.engine_only_input:
            with open(ARGS.engine_only_input) as handle:
                start_payload = json.load(handle)
            start_solution = _chronological_solution(
                start_payload.get("solution", start_payload)
            )
            start_result = M.check_feasibility(problem, start_solution)
            if not start_result["feasible"]:
                raise RuntimeError(
                    f"engine-only input is infeasible at stage {start_result['stage']}"
                )
            bays = [
                M.Bay.from_dict(data, index)
                for index, data in enumerate(problem["bays"])
            ]
            bay_weights = M._bay_weights(problem["bays"])
            assignments, bay_placed, bay_schedule, bay_loads = M._parse_solution(
                problem, start_solution
            )
            solution, _ = M._reinsertion_engine(
                problem,
                bays,
                problem["blocks"],
                bay_weights,
                problem["weights"]["w1"],
                problem["weights"]["w2"],
                problem["weights"]["w3"],
                assignments,
                bay_placed,
                bay_schedule,
                bay_loads,
                start_result["objective"],
                time.monotonic() + ARGS.timelimit,
            )
        else:
            solution = M.algorithm(problem, ARGS.timelimit)
        result = M.check_feasibility(problem, solution)
    total_s = time.monotonic() - T0

    output = {
        "submission": os.path.abspath(ARGS.submission),
        "instance": os.path.abspath(ARGS.instance),
        "timelimit": ARGS.timelimit,
        "mode": "engine_only" if ARGS.engine_only_input else "full_pipeline",
        "traced": not ARGS.no_trace,
        "config": {
            "PYTHONHASHSEED": os.environ.get("PYTHONHASHSEED"),
            "OGC_MAX_OUTER_env": os.environ.get("OGC_MAX_OUTER"),
            "OGC_MAX_RESTARTS_env": os.environ.get("OGC_MAX_RESTARTS"),
            "MAX_OUTER_module": getattr(M, "_MAX_OUTER", None),
            "MAX_RESTARTS_module": getattr(M, "_MAX_RESTARTS", None),
            "RESTARTS_module": getattr(M, "_RESTARTS", None),
            "CPSAT_module": getattr(M, "_CPSAT", None),
            "XBAY_module": getattr(M, "_XBAY", None),
            "GUROBI_module": getattr(M, "_GUROBI", None),
        },
        "result": {
            "feasible": result.get("feasible"),
            "objective": result.get("objective"),
            "z1": result.get("obj1"),
            "z2": result.get("obj2"),
            "z3": result.get("obj3"),
            "stage": result.get("stage"),
        },
        "solution_sha256": _solution_hash(solution),
        "solution": solution,
        "timing": _timing_summary(total_s),
        "trace": TRACE,
        "captured_log_tail": captured.getvalue().splitlines()[-30:],
    }

    with open(ARGS.output, "w") as handle:
        json.dump(output, handle, indent=2, sort_keys=True)

    print(
        json.dumps(
            {
                "output": ARGS.output,
                "traced": not ARGS.no_trace,
                "objective": result.get("objective"),
                "solution_sha256": output["solution_sha256"],
                "engine_sweeps": len(TRACE["engine_sweeps"]),
                "engine_outers": len(TRACE["engine_outers"]),
                "restart_decisions": len(TRACE["restart_decisions"]),
                "restart_variants": len(TRACE["restart_variants"]),
                "accounted_fraction": output["timing"]["accounted_fraction"],
                "seconds": round(total_s, 3),
            },
            sort_keys=True,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
