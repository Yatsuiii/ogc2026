"""Backward, latest-feasible access constructor.

Unlike every forward constructor in the project, this builds from the far end of the due
date horizon. Later-due blocks are fixed at their latest checker-feasible on-time slots,
leaving early space-time capacity for urgent blocks. The completed basin is then settled by
the proven access/v95 monotone engine.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dev"))

import access_graph_beam as A  # noqa: E402


def _time_candidates(state: A.State, bay_id: int, release: int, latest: int, proc: int):
    values = {release, latest}
    for entry, exit_time in state.schedules[bay_id]:
        for event in (entry, exit_time):
            values.update((event - proc - 1, event - proc, event - proc + 1,
                           event - 1, event, event + 1))
    return sorted((value for value in values if release <= value <= latest), reverse=True)


def _latest_options(
    state: A.State,
    prob: dict,
    bays: list,
    bid: int,
    bay_weights: list[float],
    w2: float,
    w3: float,
    deadline: float,
) -> list[tuple[tuple, dict]]:
    block = prob["blocks"][bid]
    release = int(block["release_time"])
    proc = int(block["processing_time"])
    latest = int(block["due_date"]) - proc
    if latest < release:
        return []
    preference_max = max(block["bay_preferences"])
    options = []
    for bay_id, bay in enumerate(bays):
        if time.monotonic() >= deadline:
            break
        all_blocks = state.placed[bay_id]
        aabbs = [placed.bounding_rect() for placed in all_blocks]
        same_positions = [(placed.x, placed.y) for placed in all_blocks]
        times = _time_candidates(state, bay_id, release, latest, proc)
        for orient in range(len(block["shape"])):
            bbox = A.bg._block_bbox(block, orient)
            if (math.ceil(-bbox[0]) > math.floor(bay.width - bbox[2])
                    or math.ceil(-bbox[1]) > math.floor(bay.height - bbox[3])):
                continue
            positions = A.M._gen_candidates(bay, all_blocks, aabbs, bbox)
            positions = list(dict.fromkeys(
                positions + same_positions + A._static_positions(bay, bbox)))
            for x, y in positions:
                if time.monotonic() >= deadline:
                    return sorted(options, key=lambda item: item[0])
                for entry in times:
                    assignment = {
                        "block_id": bid,
                        "bay_id": bay_id,
                        "x": int(x),
                        "y": int(y),
                        "orient_idx": orient,
                        "entry": entry,
                        "exit": entry + proc,
                    }
                    if not A.M._incr_feasible_insert(
                            prob, bays, state.assignments, bid, assignment):
                        continue
                    loads = state.loads.copy()
                    loads[bay_id] += block["workload"]
                    secondary = (
                        w2 * A._z2(loads, bay_weights)
                        + w3 * (preference_max - block["bay_preferences"][bay_id])
                        + 1e-4 * (y + bbox[3])
                    )
                    options.append(((-entry, secondary, bay_id, orient, x, y), assignment))
                    break
    return sorted(options, key=lambda item: item[0])


def construct(prob: dict, budget: float) -> tuple[dict, dict]:
    bays = [A.Bay.from_dict(data, bay_id) for bay_id, data in enumerate(prob["bays"])]
    bay_weights = A.M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][key]) for key in ("w1", "w2", "w3"))
    deadline = time.monotonic() + budget
    state = A.State(
        {}, [[] for _ in bays], [[] for _ in bays], [0.0] * len(bays), 0.0, (),
        frozenset(range(len(prob["blocks"]))),
    )
    order = sorted(
        range(len(prob["blocks"])),
        key=lambda bid: (
            prob["blocks"][bid]["due_date"],
            prob["blocks"][bid]["release_time"],
            bid,
        ),
        reverse=True,
    )
    backward_count = 0
    for index, bid in enumerate(order):
        local_deadline = deadline - max(3.0, 0.02 * budget)
        options = _latest_options(
            state, prob, bays, bid, bay_weights, w2, w3, local_deadline)
        if options:
            assignment = options[0][1]
            backward_count += 1
        else:
            forward = A._placement_options(
                state, prob, bays, bid, bay_weights, w1, w2, w3, cap=1)
            if not forward:
                forward = A._fallback_options(
                    state, prob, bays, bid, bay_weights, w1, w2, w3)
            if not forward:
                raise RuntimeError(f"no placement for block {bid}")
            assignment = forward[0][1]
        state = A._insert(state, prob, assignment, w1, w3)
        state.remaining -= {bid}
        if index % 25 == 24:
            print(
                f"placed={index + 1}/{len(order)} backward={backward_count} "
                f"elapsed={budget - max(0.0, deadline - time.monotonic()):.1f}s",
                flush=True,
            )
    solution = {"operations": A.M._build_operations(state.assignments)}
    result = A.M.check_feasibility(prob, solution)
    if not result["feasible"]:
        raise RuntimeError(f"backward solution failed checker: {result}")
    return solution, result


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(
            "usage: backward_access_construct.py INSTANCE BUDGET_SECONDS OUTPUT")
    instance_path, budget_text, output_path = sys.argv[1:]
    budget = float(budget_text)
    prob = json.load(open(instance_path, encoding="utf-8"))
    started = time.monotonic()
    solution, result = construct(prob, 0.55 * budget)
    raw = result["objective"]
    solution, result = A._settle_full(prob, solution, started + budget - 1.0)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(solution, handle, separators=(",", ":"))
    print(
        f"FINAL raw={raw:.0f} settled={result['objective']:.0f} "
        f"Z1={result['obj1']:.0f} elapsed={time.monotonic() - started:.1f}s",
        flush=True,
    )


if __name__ == "__main__":
    main()
