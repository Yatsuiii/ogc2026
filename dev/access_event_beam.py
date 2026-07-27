"""From-empty chronological access-regret beam constructor.

This is a separate base algorithm, not a phase of the incumbent solver and not a
variant of ``access_graph_beam``.  It builds a schedule in chronological order.
At each release/exit event it chooses which available block to admit, where to
place it, or whether to wait for the next event.  Every placement is checked at
its fixed event time against the production feasibility kernel.

The beam is guided by three quantities:

* objective already committed;
* an unavoidable-delay lower bound for every unplaced block;
* a short access probe measuring how expensive the next critical admissions
  become after the candidate placement.

Usage:
    python dev/access_event_beam.py INSTANCE_JSON BUDGET_SECONDS OUTPUT_JSON

Useful knobs:
    AE_BEAM=6 AE_FRONTIER=10 AE_BLOCK_BRANCH=4 AE_PLACE_BRANCH=2
    AE_PROBE=5 AE_WAIT_BRANCH=1 AE_CONSTRUCT=220 AE_LOG=1
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBMISSION = os.path.join(ROOT, "archive/submissions/submission_v95_dense_split15")
sys.path.insert(0, SUBMISSION)

import baseline_greedy as bg  # noqa: E402
import myalgorithm as M  # noqa: E402
from utils import Bay, Block  # noqa: E402


BEAM = max(1, int(os.environ.get("AE_BEAM", "6")))
FRONTIER = max(1, int(os.environ.get("AE_FRONTIER", "10")))
BLOCK_BRANCH = max(1, int(os.environ.get("AE_BLOCK_BRANCH", "4")))
PLACE_BRANCH = max(1, int(os.environ.get("AE_PLACE_BRANCH", "2")))
PROBE = max(0, int(os.environ.get("AE_PROBE", "5")))
WAIT_BRANCH = max(0, int(os.environ.get("AE_WAIT_BRANCH", "1")))
CONSTRUCT_CAP = float(os.environ.get("AE_CONSTRUCT", "220"))
STATIC_GRID = os.environ.get("AE_STATIC_GRID", "1") == "1"
LOG = os.environ.get("AE_LOG", "1") == "1"


@dataclass(slots=True)
class State:
    assignments: dict[int, dict]
    placed: list[list[Block]]
    schedules: list[list[tuple[int, int]]]
    loads: list[float]
    remaining: frozenset[int]
    now: int
    primary_cost: float
    order: tuple[int, ...]

    def clone(self) -> "State":
        return State(
            dict(self.assignments),
            [items.copy() for items in self.placed],
            [items.copy() for items in self.schedules],
            self.loads.copy(),
            self.remaining,
            self.now,
            self.primary_cost,
            self.order,
        )


def _z2(loads: list[float], bay_weights: list[float]) -> float:
    weighted = [weight * load for weight, load in zip(bay_weights, loads)]
    return max(weighted, default=0.0) - min(weighted, default=0.0)


def _partial(state: State, bay_weights: list[float], w2: float) -> float:
    return state.primary_cost + w2 * _z2(state.loads, bay_weights)


def _fits_count(prob: dict, bays: list[Bay], bid: int) -> int:
    block = prob["blocks"][bid]
    count = 0
    for bay in bays:
        for orient in range(len(block["shape"])):
            x0, y0, x1, y1 = bg._block_bbox(block, orient)
            if (math.ceil(-x0) <= math.floor(bay.width - x1)
                    and math.ceil(-y0) <= math.floor(bay.height - y1)):
                count += 1
    return count


def _critical_key(prob: dict, fits: list[int], bid: int, now: int) -> tuple:
    block = prob["blocks"][bid]
    completion = max(now, int(block["release_time"])) + int(block["processing_time"])
    margin = int(block["due_date"]) - completion
    return (margin, fits[bid], block["due_date"], block["processing_time"], bid)


def _critical_pool(prob: dict, fits: list[int], remaining: frozenset[int],
                   now: int, size: int, released_only: bool) -> list[int]:
    candidates = (
        bid for bid in remaining
        if not released_only or prob["blocks"][bid]["release_time"] <= now
    )
    return sorted(candidates, key=lambda bid: _critical_key(prob, fits, bid, now))[:size]


def _marks(lo: int, hi: int) -> list[int]:
    if lo > hi:
        return []
    span = hi - lo
    return sorted({lo, hi, lo + span // 4, lo + span // 2,
                   lo + (3 * span) // 4})


def _static_positions(bay: Bay, bbox: tuple[float, float, float, float]
                      ) -> list[tuple[int, int]]:
    if not STATIC_GRID:
        return []
    x0, y0, x1, y1 = bbox
    xs = _marks(math.ceil(-x0), math.floor(bay.width - x1))
    ys = _marks(math.ceil(-y0), math.floor(bay.height - y1))
    if not xs or not ys:
        return []
    positions = {(x, y) for x in xs for y in (ys[0], ys[-1])}
    positions.update((x, y) for x in (xs[0], xs[-1]) for y in ys)
    positions.add((xs[len(xs) // 2], ys[len(ys) // 2]))
    return sorted(positions)


def _active_blocks(state: State, bay_id: int, now: int) -> list[Block]:
    return [
        block for block, (entry, exit_t)
        in zip(state.placed[bay_id], state.schedules[bay_id])
        if entry <= now < exit_t
    ]


def _fixed_options(state: State, prob: dict, bays: list[Bay], bid: int, now: int,
                   bay_weights: list[float], w1: float, w2: float, w3: float,
                   cap: int) -> tuple[list[tuple[float, dict]], int]:
    """Return the best exact-feasible placements with entry fixed at ``now``."""
    block = prob["blocks"][bid]
    if block["release_time"] > now:
        return [], 0
    exit_t = now + int(block["processing_time"])
    prefs = block["bay_preferences"]
    pref_max = max(prefs)
    raw: list[tuple[float, dict]] = []
    feasible_count = 0

    for bay_id, bay in enumerate(bays):
        active = _active_blocks(state, bay_id, now)
        aabbs = [placed.bounding_rect() for placed in active]
        new_loads = state.loads.copy()
        new_loads[bay_id] += block["workload"]
        load_cost = w2 * _z2(new_loads, bay_weights)
        for orient in range(len(block["shape"])):
            bbox = bg._block_bbox(block, orient)
            if (math.ceil(-bbox[0]) > math.floor(bay.width - bbox[2])
                    or math.ceil(-bbox[1]) > math.floor(bay.height - bbox[3])):
                continue
            generated = M._gen_candidates(bay, active, aabbs, bbox)
            positions = list(dict.fromkeys(generated + _static_positions(bay, bbox)))
            for x, y in positions:
                assignment = {
                    "block_id": bid,
                    "bay_id": bay_id,
                    "x": int(x),
                    "y": int(y),
                    "orient_idx": orient,
                    "entry": now,
                    "exit": exit_t,
                }
                if not M._incr_feasible_insert(
                        prob, bays, state.assignments, bid, assignment):
                    continue
                feasible_count += 1
                tardiness = max(0, exit_t - block["due_date"])
                preference = pref_max - prefs[bay_id]
                top = y + bbox[3]
                score = (w1 * tardiness + load_cost + w3 * preference
                         + 1e-4 * top)
                raw.append((score, assignment))

    raw.sort(key=lambda item: (item[0], item[1]["bay_id"],
                               item[1]["orient_idx"], item[1]["x"], item[1]["y"]))
    result = []
    seen = set()
    for score, assignment in raw:
        key = (assignment["bay_id"], assignment["orient_idx"],
               assignment["x"], assignment["y"])
        if key in seen:
            continue
        seen.add(key)
        result.append((score, assignment))
        if len(result) >= cap:
            break
    return result, feasible_count


def _insert(state: State, prob: dict, assignment: dict, w1: float, w3: float) -> State:
    child = state.clone()
    bid = assignment["block_id"]
    block = prob["blocks"][bid]
    preference = max(block["bay_preferences"]) - block["bay_preferences"][assignment["bay_id"]]
    child.primary_cost += (
        w1 * max(0, assignment["exit"] - block["due_date"]) + w3 * preference
    )
    M._insert_block(assignment, child.placed, child.schedules,
                    child.loads, prob["blocks"], child.assignments)
    child.remaining = state.remaining - {bid}
    child.order += (bid,)
    return child


def _next_event(state: State, prob: dict) -> int | None:
    events = [
        int(prob["blocks"][bid]["release_time"])
        for bid in state.remaining
        if prob["blocks"][bid]["release_time"] > state.now
    ]
    events.extend(
        int(exit_t)
        for schedule in state.schedules
        for _entry, exit_t in schedule
        if exit_t > state.now
    )
    return min(events) if events else None


def _lower_bound(state: State, prob: dict, w1: float) -> float:
    delay = 0
    for bid in state.remaining:
        block = prob["blocks"][bid]
        earliest = max(state.now, int(block["release_time"])) + int(block["processing_time"])
        delay += max(0, earliest - int(block["due_date"]))
    return w1 * delay


def _probe_penalty(state: State, prob: dict, bays: list[Bay], fits: list[int],
                   bay_weights: list[float], w1: float, w2: float, w3: float,
                   deadline: float) -> float:
    if PROBE == 0 or not state.remaining:
        return 0.0
    pool = _critical_pool(prob, fits, state.remaining, state.now, PROBE,
                          released_only=False)
    penalty = 0.0
    for bid in pool:
        if time.monotonic() >= deadline:
            break
        block = prob["blocks"][bid]
        probe_time = max(state.now, int(block["release_time"]))
        options, count = _fixed_options(
            state, prob, bays, bid, probe_time, bay_weights, w1, w2, w3, cap=1)
        unavoidable = w1 * max(0, probe_time + block["processing_time"] - block["due_date"])
        if not options:
            penalty += w1 * max(1, block["processing_time"])
        else:
            # Only charge damage above the chronological tardiness lower bound.
            penalty += max(0.0, options[0][0] - unavoidable)
            if count <= 2:
                penalty += 0.15 * w1
    return penalty


def _rank(state: State, prob: dict, bays: list[Bay], fits: list[int],
          bay_weights: list[float], w1: float, w2: float, w3: float,
          deadline: float) -> float:
    return (_partial(state, bay_weights, w2)
            + _lower_bound(state, prob, w1)
            + 0.35 * _probe_penalty(
                state, prob, bays, fits, bay_weights, w1, w2, w3, deadline))


def _actions_at(state: State, prob: dict, bays: list[Bay], fits: list[int],
                bay_weights: list[float], w1: float, w2: float, w3: float,
                now: int) -> list[tuple[tuple, dict]]:
    pool = _critical_pool(prob, fits, state.remaining, now, FRONTIER,
                          released_only=True)
    by_block = []
    for bid in pool:
        options, feasible_count = _fixed_options(
            state, prob, bays, bid, now, bay_weights, w1, w2, w3,
            cap=PLACE_BRANCH)
        if not options:
            continue
        block = prob["blocks"][bid]
        margin = block["due_date"] - (now + block["processing_time"])
        alternate_gap = options[-1][0] - options[0][0] if len(options) > 1 else w1
        # Low margin and few surviving placements indicate a block whose access
        # is about to disappear.  Regret breaks ties before EDD.
        block_key = (margin, feasible_count, -alternate_gap,
                     block["due_date"], block["processing_time"], bid)
        by_block.append((block_key, options))
    by_block.sort(key=lambda item: item[0])
    actions = []
    for block_key, options in by_block[:BLOCK_BRANCH]:
        for option_rank, (_score, assignment) in enumerate(options):
            actions.append((block_key + (option_rank,), assignment))
    return actions


def _wait_actions(state: State, prob: dict, bays: list[Bay], fits: list[int],
                  bay_weights: list[float], w1: float, w2: float,
                  w3: float) -> list[tuple[tuple, dict, int]]:
    event = _next_event(state, prob)
    while event is not None:
        actions = _actions_at(
            state, prob, bays, fits, bay_weights, w1, w2, w3, event)
        if actions:
            return [(key, assignment, event) for key, assignment in actions]
        shadow = state.clone()
        shadow.now = event
        event = _next_event(shadow, prob)
    return []


def _expand(state: State, prob: dict, bays: list[Bay], fits: list[int],
            bay_weights: list[float], w1: float, w2: float,
            w3: float) -> list[State]:
    direct = _actions_at(
        state, prob, bays, fits, bay_weights, w1, w2, w3, state.now)
    children = []
    for _key, assignment in direct:
        children.append(_insert(state, prob, assignment, w1, w3))

    if not direct or WAIT_BRANCH:
        waited = _wait_actions(
            state, prob, bays, fits, bay_weights, w1, w2, w3)
        for _key, assignment, event in waited[:WAIT_BRANCH if direct else BLOCK_BRANCH]:
            waiting = state.clone()
            waiting.now = event
            children.append(_insert(waiting, prob, assignment, w1, w3))
    return children


def _signature(state: State) -> tuple:
    active_counts = tuple(
        sum(entry <= state.now < exit_t for entry, exit_t in schedule)
        for schedule in state.schedules
    )
    recent = tuple(
        (bid, state.assignments[bid]["bay_id"], state.assignments[bid]["orient_idx"])
        for bid in state.order[-3:]
    )
    return state.now, active_counts, recent


def _prune(states: list[State], width: int, prob: dict, bays: list[Bay],
           fits: list[int], bay_weights: list[float], w1: float, w2: float,
           w3: float, deadline: float) -> list[State]:
    scored = [
        (_rank(state, prob, bays, fits, bay_weights, w1, w2, w3, deadline), index, state)
        for index, state in enumerate(states)
    ]
    scored.sort(key=lambda item: (item[0], item[1]))
    kept = []
    seen = set()
    for _score, _index, state in scored:
        signature = _signature(state)
        if signature in seen:
            continue
        seen.add(signature)
        kept.append(state)
        if len(kept) >= width:
            break
    return kept


def _force_complete(state: State, prob: dict, bays: list[Bay], fits: list[int],
                    bay_weights: list[float], w1: float, w2: float,
                    w3: float) -> State:
    """Deterministic completion used only when the search budget is exhausted."""
    current = state
    while current.remaining:
        actions = _expand(
            current, prob, bays, fits, bay_weights, w1, w2, w3)
        if actions:
            current = min(
                actions,
                key=lambda item: _partial(item, bay_weights, w2)
                                  + _lower_bound(item, prob, w1),
            )
            continue
        bid = min(
            current.remaining,
            key=lambda item: _critical_key(prob, fits, item, current.now),
        )
        assignment = M._force_place_assign(bid, prob, bays, current.schedules)
        current = _insert(current, prob, assignment, w1, w3)
        current.now = max(current.now, assignment["entry"])
    return current


def _order_keys(state: State) -> dict[str, list[tuple[str, int]]]:
    keys: dict[str, list[tuple[str, int]]] = {}
    for bid in state.order:
        assignment = state.assignments[bid]
        keys.setdefault(str(assignment["entry"]), []).append(("ENTRY", bid))
        keys.setdefault(str(assignment["exit"]), []).append(("EXIT", bid))
    return keys


def construct(prob: dict, budget: float) -> tuple[dict, dict]:
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][key]) for key in ("w1", "w2", "w3"))
    fits = [_fits_count(prob, bays, bid) for bid in range(len(prob["blocks"]))]
    first_release = min(int(block["release_time"]) for block in prob["blocks"])
    initial = State(
        {}, [[] for _ in bays], [[] for _ in bays], [0.0] * len(bays),
        frozenset(range(len(prob["blocks"]))), first_release, 0.0, (),
    )
    beam = [initial]
    started = time.monotonic()
    deadline = started + budget
    depth = 0

    while depth < len(prob["blocks"]):
        if time.monotonic() >= deadline - 8.0:
            beam = [_force_complete(
                beam[0], prob, bays, fits, bay_weights, w1, w2, w3)]
            break
        expanded = []
        for state in beam:
            expanded.extend(_expand(
                state, prob, bays, fits, bay_weights, w1, w2, w3))
        if not expanded:
            beam = [_force_complete(
                beam[0], prob, bays, fits, bay_weights, w1, w2, w3)]
            break
        beam = _prune(
            expanded, BEAM, prob, bays, fits, bay_weights, w1, w2, w3,
            deadline - 8.0)
        depth += 1
        if LOG and (depth % 5 == 0 or depth == len(prob["blocks"])):
            best = min(
                _partial(state, bay_weights, w2) + _lower_bound(state, prob, w1)
                for state in beam
            )
            print(f"depth={depth:>3}/{len(prob['blocks'])} beam={len(beam)} "
                  f"time={beam[0].now:>3} bound={best:,.0f} "
                  f"elapsed={time.monotonic() - started:.1f}s", flush=True)

    candidates = []
    for state in beam:
        if state.remaining:
            state = _force_complete(
                state, prob, bays, fits, bay_weights, w1, w2, w3)
        operations = M._build_operations(state.assignments, _order_keys(state))
        solution = {"operations": operations}
        result = M.check_feasibility(prob, solution)
        if result["feasible"]:
            candidates.append((result["objective"], solution, result))
    if not candidates:
        raise RuntimeError("no chronological beam state passed the final checker")
    _objective, solution, result = min(candidates, key=lambda item: item[0])
    return solution, result


def _settle(prob: dict, solution: dict, deadline: float) -> tuple[dict, dict]:
    result = M.check_feasibility(prob, solution)
    if not result["feasible"] or time.monotonic() >= deadline - 1.0:
        return solution, result
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][key]) for key in ("w1", "w2", "w3"))
    assignments, placed, schedules, loads = M._parse_solution(prob, solution)
    settled, _objective = M._reinsertion_engine(
        prob, bays, prob["blocks"], bay_weights, w1, w2, w3,
        assignments, placed, schedules, loads, result["objective"], deadline,
    )
    settled_result = M.check_feasibility(prob, settled)
    if settled_result["feasible"] and settled_result["objective"] < result["objective"]:
        return settled, settled_result
    return solution, result


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    instance_path, budget_text, output_path = sys.argv[1:]
    budget = float(budget_text)
    with open(instance_path, encoding="utf-8") as handle:
        prob = json.load(handle)

    M._blk_memo.clear()
    M._base_packs.clear()
    M._order_keys.clear()
    started = time.monotonic()
    construct_budget = min(CONSTRUCT_CAP, max(10.0, budget - 20.0))
    solution, result = construct(prob, construct_budget)
    raw = result["objective"]
    solution, result = _settle(prob, solution, started + budget - 1.0)
    elapsed = time.monotonic() - started

    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(solution, handle, indent=2, sort_keys=True)
    print(f"RAW {raw:,.0f} -> FINAL {result['objective']:,.0f} "
          f"Z1={result['obj1']:,.0f} Z2={result['obj2']:,.0f} "
          f"Z3={result['obj3']:,.0f} feasible={result['feasible']} "
          f"elapsed={elapsed:.1f}s output={output_path}", flush=True)


if __name__ == "__main__":
    main()
