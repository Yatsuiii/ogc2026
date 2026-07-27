"""Exact-geometry construction-order portfolio for a v81 incumbent."""
from __future__ import annotations

import argparse
import copy
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUB = os.environ.get("SUB", os.path.join(ROOT, "archive/submissions/submission_v81"))
if SUB not in sys.path:
    sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _orders(prob: dict, incumbent: dict) -> list[tuple[str, list[int]]]:
    blocks = prob["blocks"]
    ids = list(range(len(blocks)))

    def values(b: int):
        block = blocks[b]
        release = int(block["release_time"])
        proc = int(block["processing_time"])
        due = int(block["due_date"])
        return release, proc, due, due - release - proc

    orders = [
        ("latest-start", sorted(ids, key=lambda b: (
            values(b)[2] - values(b)[1], values(b)[2], values(b)[0], b))),
        ("minimum-slack", sorted(ids, key=lambda b: (
            values(b)[3], values(b)[2], -values(b)[1], b))),
        ("edd-long", sorted(ids, key=lambda b: (
            values(b)[2], -values(b)[1], values(b)[0], b))),
        ("edd-short", sorted(ids, key=lambda b: (
            values(b)[2], values(b)[1], values(b)[0], b))),
        ("release-latest-start", sorted(ids, key=lambda b: (
            values(b)[0], values(b)[2] - values(b)[1], -values(b)[1], b))),
        ("short-processing", sorted(ids, key=lambda b: (
            values(b)[1], values(b)[2], values(b)[0], b))),
        ("long-processing", sorted(ids, key=lambda b: (
            -values(b)[1], values(b)[2], values(b)[0], b))),
        ("incumbent-entry", sorted(ids, key=lambda b: (
            incumbent[b]["entry"], values(b)[2], b))),
    ]
    for seed, jitter in ((11, 3), (23, 7), (47, 14), (89, 25)):
        rng = random.Random(seed)
        noise = {b: rng.uniform(-jitter, jitter) for b in ids}
        orders.append((f"edd-jitter-{jitter}", sorted(ids, key=lambda b: (
            values(b)[2] + noise[b], values(b)[0], -values(b)[1], b))))
    return orders


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("instance")
    parser.add_argument("incumbent")
    parser.add_argument("seconds", nargs="?", type=float, default=300.0)
    parser.add_argument("--settles", type=int, default=5)
    parser.add_argument("--out")
    args = parser.parse_args()

    prob = json.load(open(args.instance))
    incumbent, _, _, _ = M._parse_solution(prob, json.load(open(args.incumbent)))
    incumbent_solution = {"operations": M._build_operations(incumbent)}
    incumbent_result = check_feasibility(prob, incumbent_solution)
    blocks = prob["blocks"]
    bays = [Bay.from_dict(data, j) for j, data in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    weights = prob["weights"]
    started = time.monotonic()
    deadline = started + args.seconds

    starts = []
    for name, order in _orders(prob, incumbent):
        if deadline - time.monotonic() < 10.0:
            break
        state = M._ordered_start(
            prob, bays, blocks, bay_weights,
            weights["w1"], weights["w2"], weights["w3"], order,
            min(deadline - 5.0, time.monotonic() + 20.0))
        if state is None:
            print(f"start {name}: timeout", flush=True)
            continue
        solution = {"operations": M._build_operations(state[0])}
        result = check_feasibility(prob, solution)
        print(
            f"start {name}: feasible={result['feasible']} "
            f"obj={result.get('objective')} Z1={result.get('obj1')}",
            flush=True,
        )
        if result["feasible"]:
            starts.append((float(result["objective"]), name, copy.deepcopy(state)))

    starts.sort(key=lambda row: row[0])
    best_solution, best_result = incumbent_solution, incumbent_result
    candidates = starts[:args.settles]
    for index, (raw_obj, name, state) in enumerate(candidates):
        remaining = deadline - time.monotonic()
        slots = len(candidates) - index
        if remaining < 5.0:
            break
        trial_deadline = time.monotonic() + max(3.0, (remaining - 2.0) / slots)
        out = M._restart_candidate(
            prob, bays, blocks, bay_weights,
            weights["w1"], weights["w2"], weights["w3"], state,
            min(deadline - 1.0, trial_deadline))
        if out is None:
            print(f"settle {name}: no candidate", flush=True)
            continue
        solution, result = out
        print(
            f"settle {name}: raw={raw_obj:.0f} feasible={result['feasible']} "
            f"obj={result.get('objective')} Z1={result.get('obj1')}",
            flush=True,
        )
        if result["feasible"] and result["objective"] < best_result["objective"]:
            best_solution, best_result = solution, result

    print(
        f"FINAL {incumbent_result['objective']:.0f}->{best_result['objective']:.0f} "
        f"delta={best_result['objective'] - incumbent_result['objective']:+.0f} "
        f"elapsed={time.monotonic() - started:.1f}s",
        flush=True,
    )
    if args.out:
        with open(args.out, "w") as handle:
            json.dump(best_solution, handle, sort_keys=True)


if __name__ == "__main__":
    main()
