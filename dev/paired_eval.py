#!/usr/bin/env python3
"""Serial paired evaluation with repeated runs and deterministic order balancing.

The harness is deliberately external to the solver. Each arm runs in a fresh
Python process, and each result is recomputed with that submission's official
checker. Use identical A/B submission paths to estimate the false-positive
noise floor of the evaluation protocol.

Example:
    python3 dev/paired_eval.py archive/submissions/submission_v39 archive/submissions/submission_v39 \
        dev/results/r02_v39_aa_60.json 60 3
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time
from typing import Any


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_INSTANCES = (1, 5, 9, 13, 18, 21, 26, 31, 38, 40)

WORKER = r"""
import contextlib
import hashlib
import io
import json
import os
import sys
import time

submission, instance, budget = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(submission))
import myalgorithm as M

with open(instance) as handle:
    problem = json.load(handle)

started = time.monotonic()
captured = io.StringIO()
with contextlib.redirect_stdout(captured):
    solution = M.algorithm(problem, budget)
    result = M.check_feasibility(problem, solution)
elapsed = time.monotonic() - started
canonical = json.dumps(solution, sort_keys=True, separators=(",", ":")).encode()

print(json.dumps({
    "feasible": result.get("feasible"),
    "objective": result.get("objective"),
    "z1": result.get("obj1"),
    "z2": result.get("obj2"),
    "z3": result.get("obj3"),
    "stage": result.get("stage"),
    "seconds": elapsed,
    "solution_sha256": hashlib.sha256(canonical).hexdigest(),
    "log_tail": captured.getvalue().splitlines()[-8:],
}, sort_keys=True))
"""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("submission_a")
    parser.add_argument("submission_b")
    parser.add_argument("output")
    parser.add_argument("timelimit", type=float)
    parser.add_argument("repeats", type=int)
    parser.add_argument(
        "--instances",
        default=",".join(str(value) for value in DEFAULT_INSTANCES),
        help="Comma-separated problem numbers.",
    )
    parser.add_argument("--bootstrap", type=int, default=10000)
    return parser.parse_args()


def _instance_path(number: int) -> str:
    directory = "instances" if number <= 20 else "instances2"
    return os.path.join(ROOT, "dev", directory, f"prob_{number}.json")


def _run_arm(
    submission: str, instance: str, timelimit: float, arm: str, timeout: float
) -> dict[str, Any]:
    environment = os.environ.copy()
    environment["PYTHONHASHSEED"] = "0"
    started = time.monotonic()
    try:
        process = subprocess.run(
            [sys.executable, "-c", WORKER, submission, instance, str(timelimit)],
            cwd=ROOT,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        return {
            "arm": arm,
            "status": "timeout",
            "wall_seconds": time.monotonic() - started,
            "error": str(error),
        }

    lines = process.stdout.strip().splitlines()
    if process.returncode != 0 or not lines:
        return {
            "arm": arm,
            "status": "process_error",
            "returncode": process.returncode,
            "wall_seconds": time.monotonic() - started,
            "stderr_tail": process.stderr.splitlines()[-12:],
            "stdout_tail": lines[-12:],
        }
    try:
        result = json.loads(lines[-1])
    except json.JSONDecodeError as error:
        return {
            "arm": arm,
            "status": "parse_error",
            "returncode": process.returncode,
            "wall_seconds": time.monotonic() - started,
            "error": str(error),
            "stdout_tail": lines[-12:],
        }
    result.update(
        {
            "arm": arm,
            "status": "ok",
            "returncode": process.returncode,
            "wall_seconds": time.monotonic() - started,
        }
    )
    return result


def _bootstrap_mean_ci(
    values: list[float], samples: int, seed: int = 0x0A2026
) -> tuple[float | None, float | None]:
    if not values or samples <= 0:
        return None, None
    generator = random.Random(seed)
    count = len(values)
    means = []
    for _ in range(samples):
        means.append(
            sum(values[generator.randrange(count)] for _ in range(count)) / count
        )
    means.sort()
    low_index = max(0, math.floor(0.025 * samples))
    high_index = min(samples - 1, math.ceil(0.975 * samples) - 1)
    return means[low_index], means[high_index]


def _summarize(records: list[dict[str, Any]], bootstrap: int) -> dict[str, Any]:
    grouped: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault((record["instance"], record["repeat"]), {})[
            record["arm"]
        ] = record

    pairs = []
    for (instance, repeat), arms in sorted(grouped.items()):
        a, b = arms.get("A"), arms.get("B")
        pair = {"instance": instance, "repeat": repeat}
        if (
            a is None
            or b is None
            or a.get("status") != "ok"
            or b.get("status") != "ok"
            or not a.get("feasible")
            or not b.get("feasible")
            or a.get("objective") is None
            or b.get("objective") is None
        ):
            pair["status"] = "invalid"
        else:
            objective_a = float(a["objective"])
            objective_b = float(b["objective"])
            delta = objective_b - objective_a
            relative = delta / max(abs(objective_a), 1.0)
            pair.update(
                {
                    "status": "ok",
                    "objective_a": objective_a,
                    "objective_b": objective_b,
                    "delta_b_minus_a": delta,
                    "relative_delta": relative,
                    "same_solution": (
                        a.get("solution_sha256") == b.get("solution_sha256")
                    ),
                }
            )
        pairs.append(pair)

    valid = [pair for pair in pairs if pair["status"] == "ok"]
    relative = [pair["relative_delta"] for pair in valid]
    raw = [pair["delta_b_minus_a"] for pair in valid]
    low, high = _bootstrap_mean_ci(relative, bootstrap)
    wins_b = sum(value < -1e-12 for value in raw)
    wins_a = sum(value > 1e-12 for value in raw)
    ties = len(raw) - wins_a - wins_b

    by_instance = {}
    for pair in valid:
        by_instance.setdefault(pair["instance"], []).append(pair["relative_delta"])
    instance_summary = {}
    for instance, values in sorted(by_instance.items()):
        signs = {
            -1 if value < -1e-12 else 1 if value > 1e-12 else 0
            for value in values
        }
        nonzero = signs - {0}
        instance_summary[instance] = {
            "repeats": len(values),
            "mean_relative_delta": statistics.fmean(values),
            "min_relative_delta": min(values),
            "max_relative_delta": max(values),
            "sign_stable_nonzero": len(nonzero) == 1 and 0 not in signs,
            "all_ties": signs == {0},
        }

    systematic = bool(
        low is not None and high is not None and (low > 0.0 or high < 0.0)
    )
    return {
        "pairs": pairs,
        "summary": {
            "valid_pairs": len(valid),
            "invalid_pairs": len(pairs) - len(valid),
            "a_wins": wins_a,
            "b_wins": wins_b,
            "ties": ties,
            "same_solution_pairs": sum(pair["same_solution"] for pair in valid),
            "mean_relative_delta": (
                statistics.fmean(relative) if relative else None
            ),
            "median_relative_delta": (
                statistics.median(relative) if relative else None
            ),
            "mean_absolute_relative_delta": (
                statistics.fmean(abs(value) for value in relative)
                if relative
                else None
            ),
            "max_absolute_relative_delta": (
                max((abs(value) for value in relative), default=None)
            ),
            "bootstrap_mean_relative_ci95": [low, high],
            "systematic_arm_winner": systematic,
            "instances": instance_summary,
        },
    }


def _write_output(path: str, payload: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    temporary = f"{path}.tmp"
    with open(temporary, "w") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    os.replace(temporary, path)


def main() -> None:
    args = _parse_args()
    if args.repeats <= 0:
        raise ValueError("repeats must be positive")
    instances = [int(value) for value in args.instances.split(",") if value]
    if len(set(instances)) != len(instances):
        raise ValueError("instances must be unique")
    for number in instances:
        path = _instance_path(number)
        if not os.path.exists(path):
            raise FileNotFoundError(path)

    submissions = {
        "A": os.path.abspath(args.submission_a),
        "B": os.path.abspath(args.submission_b),
    }
    payload: dict[str, Any] = {
        "protocol": {
            "python": sys.version,
            "python_executable": sys.executable,
            "PYTHONHASHSEED": "0",
            "serial": True,
            "timelimit": args.timelimit,
            "repeats": args.repeats,
            "instances": instances,
            "bootstrap_samples": args.bootstrap,
            "submission_a": submissions["A"],
            "submission_b": submissions["B"],
            "same_submission": submissions["A"] == submissions["B"],
            "order_rule": "A,B when (instance_index+repeat) even; B,A otherwise",
        },
        "records": [],
        "analysis": {},
    }
    timeout = max(args.timelimit + 90.0, args.timelimit * 1.75)
    total = len(instances) * args.repeats * 2
    completed = 0

    for instance_index, number in enumerate(instances):
        instance_name = f"prob_{number}"
        instance_path = _instance_path(number)
        for repeat in range(args.repeats):
            order = ("A", "B") if (instance_index + repeat) % 2 == 0 else ("B", "A")
            pair_records = []
            for position, arm in enumerate(order):
                result = _run_arm(
                    submissions[arm],
                    instance_path,
                    args.timelimit,
                    arm,
                    timeout,
                )
                result.update(
                    {
                        "instance": instance_name,
                        "instance_number": number,
                        "repeat": repeat,
                        "order_position": position,
                    }
                )
                payload["records"].append(result)
                pair_records.append(result)
                completed += 1
                print(
                    f"[{completed:02d}/{total}] {instance_name} repeat={repeat} "
                    f"arm={arm} order={position} status={result['status']} "
                    f"obj={result.get('objective')} sec={result.get('seconds')}",
                    flush=True,
                )
            payload["analysis"] = _summarize(
                payload["records"], args.bootstrap
            )
            _write_output(args.output, payload)

    summary = payload["analysis"]["summary"]
    print(
        "DONE "
        f"pairs={summary['valid_pairs']} invalid={summary['invalid_pairs']} "
        f"A/B/tie={summary['a_wins']}/{summary['b_wins']}/{summary['ties']} "
        f"mean_abs_rel={summary['mean_absolute_relative_delta']} "
        f"CI={summary['bootstrap_mean_relative_ci95']} "
        f"systematic={summary['systematic_arm_winner']} -> {args.output}",
        flush=True,
    )


if __name__ == "__main__":
    main()
