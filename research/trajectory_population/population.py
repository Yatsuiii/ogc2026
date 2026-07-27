"""From-empty population of complete chronological dispatch trajectories.

Usage: population.py INSTANCE BUDGET OUTPUT META

Unlike the earlier event beam, this solver never spends the whole budget on partial
states.  Each rollout commits one complete chronological schedule, then restarts with a
different urgency/access policy.  Geometry and Stage-5 feasibility come from the trusted
kernel, but no incumbent assignment, timing, position, or ordering is consumed.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
import random
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SUB = os.path.join(ROOT, "archive/workspaces/submission_v102_router_work")
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import _v95_core as core  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402


POS_CAP = max(4, int(os.environ.get("TP_POS", "16")))
READY_SCAN = max(1, int(os.environ.get("TP_READY", "8")))
LOG = os.environ.get("TP_LOG", "1") == "1"
SEED = int(os.environ.get("TP_SEED", "20260719"))


@dataclass(slots=True)
class State:
    now: int
    assignments: dict[int, dict]
    remaining: set[int]
    loads: list[float]


def _bay_weights(prob: dict) -> list[float]:
    areas = [bay["width"] * bay["height"] for bay in prob["bays"]]
    average = sum(areas) / len(areas)
    return [average / area for area in areas]


def _z2(loads: list[float], bay_weights: list[float]) -> float:
    weighted = [load * weight for load, weight in zip(loads, bay_weights)]
    return max(weighted) - min(weighted)


def _marks(lo: int, hi: int) -> list[int]:
    span = hi - lo
    return sorted({lo, hi, lo + span // 4, lo + span // 2,
                   lo + (3 * span) // 4})


def _grid(bay: Bay, bbox: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    x0, y0, x1, y1 = bbox
    xmin, ymin = math.ceil(-x0), math.ceil(-y0)
    xmax, ymax = math.floor(bay.width - x1), math.floor(bay.height - y1)
    if xmin > xmax or ymin > ymax:
        return []
    xs, ys = _marks(xmin, xmax), _marks(ymin, ymax)
    edge = [(x, y) for x in xs for y in (ys[0], ys[-1])]
    edge.extend((x, y) for y in ys for x in (xs[0], xs[-1]))
    edge.append((xs[len(xs) // 2], ys[len(ys) // 2]))
    return list(dict.fromkeys(edge))


def _active(prob: dict, state: State, bay_id: int) -> list[Block]:
    result = []
    for bid, assignment in state.assignments.items():
        if assignment["bay_id"] != bay_id or assignment["exit"] <= state.now:
            continue
        result.append(Block(bid, prob["blocks"][bid], assignment["x"],
                            assignment["y"], assignment["orient_idx"]))
    return result


def _positions(bay: Bay, active: list[Block], bbox: tuple) -> list[tuple[int, int]]:
    points = core._gen_candidates(
        bay, active, [block.bounding_rect() for block in active], bbox
    )
    points.extend(_grid(bay, bbox))
    return list(dict.fromkeys((int(x), int(y)) for x, y in points))[:POS_CAP]


def _priority(prob: dict, state: State, bid: int, mode: int,
              jitter: dict[int, float]) -> tuple:
    block = prob["blocks"][bid]
    release = int(block["release_time"])
    proc = int(block["processing_time"])
    due = int(block["due_date"])
    slack = due - max(state.now, release) - proc
    pref_span = max(block["bay_preferences"]) - min(block["bay_preferences"])
    area = min(
        (bg._block_bbox(block, orient)[2] - bg._block_bbox(block, orient)[0])
        * (bg._block_bbox(block, orient)[3] - bg._block_bbox(block, orient)[1])
        for orient in range(len(block["shape"]))
    )
    keys = (
        (due, slack, -proc, -area),
        (slack, due, -area, -proc),
        (slack, -area, due, -proc),
        (due, -pref_span, -area, -proc),
        (slack, -proc, -pref_span, -area),
        (due + 0.35 * slack, -area, -proc, -pref_span),
    )
    return (*keys[mode % len(keys)], jitter[bid], bid)


def _placement(prob: dict, bays: list[Bay], state: State, bid: int,
               bay_weights: list[float], mode: int, rng: random.Random) -> dict | None:
    block = prob["blocks"][bid]
    weights = prob["weights"]
    proc, due = int(block["processing_time"]), int(block["due_date"])
    prefs, pref_max = block["bay_preferences"], max(block["bay_preferences"])
    options: list[tuple[float, dict]] = []
    for bay_id, bay in enumerate(bays):
        active = _active(prob, state, bay_id)
        for orient in range(len(block["shape"])):
            bbox = bg._block_bbox(block, orient)
            for x, y in _positions(bay, active, bbox):
                candidate = {
                    "block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                    "orient_idx": orient, "entry": state.now,
                    "exit": state.now + proc,
                }
                if not core._incr_feasible_insert(
                        prob, bays, state.assignments, bid, candidate):
                    continue
                loads = state.loads.copy()
                loads[bay_id] += float(block["workload"])
                top = y + bbox[3]
                edge = min(x + bbox[0], bay.width - x - bbox[2])
                congestion = len(active) * proc
                score = (
                    weights["w1"] * max(0, candidate["exit"] - due)
                    + weights["w2"] * _z2(loads, bay_weights)
                    + weights["w3"] * (pref_max - prefs[bay_id])
                    + (0.04 + 0.03 * (mode % 3)) * top
                    + (0.002 if mode % 2 else -0.002) * edge
                    + (0.01 if mode in (2, 5) else 0.0) * congestion
                    + rng.random() * (0.1 + 0.05 * mode)
                )
                options.append((score, candidate))
    if not options:
        return None
    options.sort(key=lambda item: item[0])
    # Later policies occasionally take the second distinct bay/orientation choice.
    if mode >= 4 and len(options) > 1 and rng.random() < 0.12:
        first_sig = (options[0][1]["bay_id"], options[0][1]["orient_idx"])
        for _score, candidate in options[1:]:
            if (candidate["bay_id"], candidate["orient_idx"]) != first_sig:
                return candidate
    return options[0][1]


def _next_event(prob: dict, state: State) -> int | None:
    times = [assignment["exit"] for assignment in state.assignments.values()
             if assignment["exit"] > state.now]
    times.extend(int(prob["blocks"][bid]["release_time"])
                 for bid in state.remaining
                 if int(prob["blocks"][bid]["release_time"]) > state.now)
    return min(times) if times else None


def _rollout(prob: dict, bays: list[Bay], mode: int, seed: int,
             deadline: float) -> dict | None:
    rng = random.Random(seed)
    now = min(int(block["release_time"]) for block in prob["blocks"])
    state = State(now, {}, set(range(len(prob["blocks"]))), [0.0] * len(bays))
    bay_weights = _bay_weights(prob)
    jitter = {bid: rng.random() for bid in state.remaining}
    while state.remaining and time.monotonic() < deadline:
        ready = [bid for bid in state.remaining
                 if int(prob["blocks"][bid]["release_time"]) <= state.now]
        ready.sort(key=lambda bid: _priority(prob, state, bid, mode, jitter))
        chosen = None
        for bid in ready[:READY_SCAN]:
            candidate = _placement(prob, bays, state, bid, bay_weights, mode, rng)
            if candidate is not None:
                chosen = bid, candidate
                break
        if chosen is not None:
            bid, candidate = chosen
            state.assignments[bid] = candidate
            state.loads[candidate["bay_id"]] += float(prob["blocks"][bid]["workload"])
            state.remaining.remove(bid)
            continue
        event = _next_event(prob, state)
        if event is None or event <= state.now:
            return None
        state.now = event
    if state.remaining:
        return None
    return {"operations": core._build_operations(state.assignments)}


def solve(prob: dict, budget: float) -> tuple[dict | None, dict]:
    started, deadline = time.monotonic(), time.monotonic() + budget
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    best_sol, best_rc = None, None
    trials = complete = 0
    while time.monotonic() < deadline - 0.5:
        mode = trials % 6
        trial_start = time.monotonic()
        sol = _rollout(prob, bays, mode, SEED + trials * 104729, deadline - 0.25)
        trials += 1
        if sol is None:
            if LOG:
                print(f"trial={trials} mode={mode} incomplete "
                      f"sec={time.monotonic() - trial_start:.1f}", flush=True)
            continue
        rc = check_feasibility(prob, sol)
        if rc.get("feasible"):
            complete += 1
            if best_rc is None or rc["objective"] < best_rc["objective"]:
                best_sol, best_rc = sol, rc
        if LOG:
            print(f"trial={trials} mode={mode} obj={rc.get('objective')} "
                  f"best={best_rc and best_rc['objective']} "
                  f"sec={time.monotonic() - trial_start:.1f}", flush=True)
    return best_sol, {
        "elapsed": time.monotonic() - started,
        "trials": trials,
        "complete": complete,
        "objective": None if best_rc is None else best_rc["objective"],
        "rc": best_rc,
    }


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as handle:
        prob = json.load(handle)
    sol, meta = solve(prob, float(sys.argv[2]))
    if sol is not None:
        with open(sys.argv[3], "w", encoding="utf-8") as handle:
            json.dump(sol, handle, separators=(",", ":"))
    with open(sys.argv[4], "w", encoding="utf-8") as handle:
        json.dump(meta, handle, indent=2)
    print(json.dumps(meta, indent=2), flush=True)


if __name__ == "__main__":
    main()
