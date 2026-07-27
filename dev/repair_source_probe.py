"""Repair an infeasible low-objective source, then settle it with the v81 engine.

This is a research harness only. It never replaces the feasible incumbent unless
the organizer checker confirms a strict objective improvement.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.environ.get("SUB", os.path.join(ROOT, "archive/submissions/submission_v81"))
if SUB not in sys.path:
    sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _read_state(prob: dict, path: str):
    raw = json.load(open(path))
    return M._parse_solution(prob, raw)


def _checked(prob: dict, assignments: dict) -> tuple[dict, dict]:
    solution = {"operations": M._build_operations(assignments)}
    return solution, check_feasibility(prob, solution)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("instance")
    parser.add_argument("incumbent")
    parser.add_argument("source")
    parser.add_argument("seconds", nargs="?", type=float, default=300.0)
    parser.add_argument("--repair-seconds", type=float, default=45.0)
    parser.add_argument("--out")
    args = parser.parse_args()

    prob = json.load(open(args.instance))
    incumbent, _, _, _ = _read_state(prob, args.incumbent)
    incumbent_solution, incumbent_result = _checked(prob, incumbent)
    if not incumbent_result["feasible"]:
        raise ValueError("incumbent is not feasible")

    assignments, bay_placed, bay_schedule, bay_loads = _read_state(prob, args.source)
    _, source_result = _checked(prob, assignments)
    print(
        f"incumbent={incumbent_result['objective']:.0f} Z1={incumbent_result['obj1']:.0f} "
        f"source_feasible={source_result['feasible']} stage={source_result['stage']} "
        f"violations={len(source_result['violations'])}",
        flush=True,
    )

    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    blocks = prob["blocks"]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][key] for key in ("w1", "w2", "w3"))
    M._blk_memo.clear()

    started = time.monotonic()
    hard_deadline = started + args.seconds
    repair_deadline = min(hard_deadline, started + args.repair_seconds)
    repaired = M._repair_to_feasible(
        prob,
        bays,
        blocks,
        bay_weights,
        w1,
        w2,
        w3,
        assignments,
        bay_placed,
        bay_schedule,
        bay_loads,
        repair_deadline,
        max_iters=200,
    )
    _, repaired_result = _checked(prob, assignments)
    print(
        f"repair={repaired} elapsed={time.monotonic() - started:.1f}s "
        f"feasible={repaired_result['feasible']} stage={repaired_result['stage']} "
        f"obj={repaired_result.get('objective')} Z1={repaired_result.get('obj1')}",
        flush=True,
    )

    best_solution = incumbent_solution
    best_result = incumbent_result
    if repaired_result["feasible"]:
        if repaired_result["objective"] < best_result["objective"]:
            best_solution, best_result = _checked(prob, assignments)
        if time.monotonic() < hard_deadline - 1.0:
            settled, _ = M._reinsertion_engine(
                prob,
                bays,
                blocks,
                bay_weights,
                w1,
                w2,
                w3,
                assignments,
                bay_placed,
                bay_schedule,
                bay_loads,
                repaired_result["objective"],
                hard_deadline,
            )
            settled_result = check_feasibility(prob, settled)
            print(
                f"settled elapsed={time.monotonic() - started:.1f}s "
                f"feasible={settled_result['feasible']} "
                f"obj={settled_result.get('objective')} Z1={settled_result.get('obj1')}",
                flush=True,
            )
            if (settled_result["feasible"]
                    and settled_result["objective"] < best_result["objective"]):
                best_solution, best_result = settled, settled_result

    delta = best_result["objective"] - incumbent_result["objective"]
    print(
        f"FINAL obj={best_result['objective']:.0f} Z1={best_result['obj1']:.0f} "
        f"delta={delta:+.0f}",
        flush=True,
    )
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(best_solution, handle, sort_keys=True)


if __name__ == "__main__":
    main()
