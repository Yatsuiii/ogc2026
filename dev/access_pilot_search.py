"""From-empty pilot beam search for coupled block order and placement.

This constructor does not consume an incumbent and does not import the earlier
access-graph beam.  It searches partial schedules in short macro steps.  At each
macro boundary every surviving partial state is greedily completed to a full
feasible schedule under two different policies.  Those complete rollouts, rather
than a shallow proxy, decide which partial basins survive.

Usage:
    python dev/access_pilot_search.py INSTANCE_JSON BUDGET_SECONDS OUTPUT_JSON

Useful knobs:
    AP_BEAM=4 AP_LOCAL=8 AP_POOL=10 AP_BLOCK_BRANCH=3 AP_PLACE_BRANCH=2
    AP_MACRO=4 AP_PROBE=3 AP_CONSTRUCT=230 AP_LOG=1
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


BEAM = max(1, int(os.environ.get("AP_BEAM", "4")))
LOCAL_WIDTH = max(BEAM, int(os.environ.get("AP_LOCAL", "8")))
POOL = max(2, int(os.environ.get("AP_POOL", "10")))
BLOCK_BRANCH = max(1, int(os.environ.get("AP_BLOCK_BRANCH", "3")))
PLACE_BRANCH = max(1, int(os.environ.get("AP_PLACE_BRANCH", "2")))
MACRO = max(1, int(os.environ.get("AP_MACRO", "4")))
PROBE = max(0, int(os.environ.get("AP_PROBE", "3")))
CONSTRUCT_CAP = float(os.environ.get("AP_CONSTRUCT", "230"))
STATIC_GRID = os.environ.get("AP_STATIC_GRID", "1") == "1"
LOG = os.environ.get("AP_LOG", "1") == "1"


@dataclass(slots=True)
class State:
    assignments: dict[int, dict]
    placed: list[list[Block]]
    schedules: list[list[tuple[int, int]]]
    loads: list[float]
    remaining: frozenset[int]
    primary_cost: float
    order: tuple[int, ...]

    def clone(self) -> "State":
        return State(
            dict(self.assignments),
            [items.copy() for items in self.placed],
            [items.copy() for items in self.schedules],
            self.loads.copy(),
            self.remaining,
            self.primary_cost,
            self.order,
        )


def _z2(loads: list[float], bay_weights: list[float]) -> float:
    weighted = [weight * load for weight, load in zip(bay_weights, loads)]
    return max(weighted, default=0.0) - min(weighted, default=0.0)


def _partial(state: State, bay_weights: list[float], w2: float) -> float:
    return state.primary_cost + w2 * _z2(state.loads, bay_weights)


def _fit_count(prob: dict, bays: list[Bay], bid: int) -> int:
    data = prob["blocks"][bid]
    count = 0
    for bay in bays:
        for orient in range(len(data["shape"])):
            x0, y0, x1, y1 = bg._block_bbox(data, orient)
            if (math.ceil(-x0) <= math.floor(bay.width - x1)
                    and math.ceil(-y0) <= math.floor(bay.height - y1)):
                count += 1
    return count


def _marks(lo: int, hi: int) -> list[int]:
    if lo > hi:
        return []
    span = hi - lo
    return sorted({lo, hi, lo + span // 3, lo + span // 2,
                   lo + (2 * span) // 3})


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


def _score_assignment(state: State, prob: dict, assignment: dict,
                      bay_weights: list[float], w1: float, w2: float,
                      w3: float) -> float:
    bid = assignment["block_id"]
    data = prob["blocks"][bid]
    loads = state.loads.copy()
    loads[assignment["bay_id"]] += data["workload"]
    preference = max(data["bay_preferences"]) - data["bay_preferences"][assignment["bay_id"]]
    bbox = bg._block_bbox(data, assignment["orient_idx"])
    return (w1 * max(0, assignment["exit"] - data["due_date"])
            + w2 * _z2(loads, bay_weights)
            + w3 * preference
            + 1e-4 * (assignment["y"] + bbox[3]))


def _combo_options(state: State, prob: dict, bays: list[Bay], bid: int,
                   bay_id: int, orient: int, positions: list[tuple[int, int]],
                   bay_weights: list[float], w1: float, w2: float,
                   w3: float, cap: int) -> list[tuple[float, dict]]:
    data = prob["blocks"][bid]
    bay = bays[bay_id]
    bbox = bg._block_bbox(data, orient)
    release = int(data["release_time"])
    process = int(data["processing_time"])
    due = int(data["due_date"])
    preference = max(data["bay_preferences"]) - data["bay_preferences"][bay_id]
    remaining = positions
    result = []
    while remaining and len(result) < cap:
        _score, assignment = M._scan_candidates(
            remaining, bid, data, bay_id, orient, bbox, bay,
            state.placed[bay_id], state.schedules[bay_id], release, process,
            due, data["workload"], preference, state.loads, bay_weights,
            w1, w2, w3, float("inf"), None,
        )
        if assignment is None:
            break
        rejected = (assignment["x"], assignment["y"])
        remaining = [position for position in remaining if position != rejected]
        if not M._incr_feasible_insert(
                prob, bays, state.assignments, bid, assignment):
            continue
        result.append((
            _score_assignment(state, prob, assignment, bay_weights, w1, w2, w3),
            assignment,
        ))
    return result


def _options(state: State, prob: dict, bays: list[Bay], bid: int,
             bay_weights: list[float], w1: float, w2: float, w3: float,
             cap: int) -> tuple[list[tuple[float, dict]], int]:
    data = prob["blocks"][bid]
    raw = []
    viable_combos = 0
    per_combo = min(2, cap)
    for bay_id, bay in enumerate(bays):
        active = [
            block for block, (_entry, exit_t)
            in zip(state.placed[bay_id], state.schedules[bay_id])
            if exit_t > data["release_time"]
        ]
        aabbs = [block.bounding_rect() for block in active]
        for orient in range(len(data["shape"])):
            bbox = bg._block_bbox(data, orient)
            if (math.ceil(-bbox[0]) > math.floor(bay.width - bbox[2])
                    or math.ceil(-bbox[1]) > math.floor(bay.height - bbox[3])):
                continue
            generated = M._gen_candidates(bay, active, aabbs, bbox)
            positions = list(dict.fromkeys(generated + _static_positions(bay, bbox)))
            combo = _combo_options(
                state, prob, bays, bid, bay_id, orient, positions,
                bay_weights, w1, w2, w3, per_combo,
            )
            if combo:
                viable_combos += 1
                raw.extend(combo)
    raw.sort(key=lambda item: (item[0], item[1]["bay_id"],
                               item[1]["orient_idx"], item[1]["x"], item[1]["y"]))
    result = []
    seen = set()
    for score, assignment in raw:
        key = (assignment["bay_id"], assignment["orient_idx"],
               assignment["x"], assignment["y"], assignment["entry"])
        if key in seen:
            continue
        seen.add(key)
        result.append((score, assignment))
        if len(result) >= cap:
            break
    if result:
        return result, viable_combos

    assignment = M._force_place_assign(bid, prob, bays, state.schedules)
    return [(_score_assignment(
        state, prob, assignment, bay_weights, w1, w2, w3), assignment)], 0


def _insert(state: State, prob: dict, assignment: dict, w1: float,
            w3: float) -> State:
    child = state.clone()
    bid = assignment["block_id"]
    data = prob["blocks"][bid]
    preference = max(data["bay_preferences"]) - data["bay_preferences"][assignment["bay_id"]]
    child.primary_cost += (
        w1 * max(0, assignment["exit"] - data["due_date"]) + w3 * preference
    )
    M._insert_block(assignment, child.placed, child.schedules,
                    child.loads, prob["blocks"], child.assignments)
    child.remaining = state.remaining - {bid}
    child.order += (bid,)
    return child


def _mixed_pool(prob: dict, fits: list[int], remaining: frozenset[int],
                size: int) -> list[int]:
    blocks = prob["blocks"]
    portion = max(2, size // 3)
    edd = sorted(remaining, key=lambda bid: (
        blocks[bid]["due_date"], blocks[bid]["processing_time"], bid))[:portion]
    slack = sorted(remaining, key=lambda bid: (
        blocks[bid]["due_date"] - blocks[bid]["release_time"]
        - blocks[bid]["processing_time"], blocks[bid]["due_date"], bid))[:portion]
    scarce = sorted(remaining, key=lambda bid: (
        fits[bid], blocks[bid]["due_date"], -blocks[bid]["processing_time"], bid))[:portion]
    result = list(dict.fromkeys(edd + slack + scarce))
    if len(result) < size:
        for bid in sorted(remaining, key=lambda item: (blocks[item]["due_date"], item)):
            if bid not in result:
                result.append(bid)
            if len(result) >= size:
                break
    return result[:size]


def _evaluated_pool(state: State, prob: dict, bays: list[Bay], fits: list[int],
                    bay_weights: list[float], w1: float, w2: float, w3: float,
                    size: int, option_cap: int) -> list[tuple[tuple, int, list]]:
    evaluated = []
    for bid in _mixed_pool(prob, fits, state.remaining, size):
        options, viable = _options(
            state, prob, bays, bid, bay_weights, w1, w2, w3, option_cap)
        data = prob["blocks"][bid]
        best_assignment = options[0][1]
        margin = data["due_date"] - best_assignment["exit"]
        tardy = max(0, -margin)
        regret = options[-1][0] - options[0][0] if len(options) > 1 else w1
        # Already-tardy jobs first, then jobs closest to losing on-time access.
        key = (-tardy, margin, viable, -regret,
               data["due_date"], data["processing_time"], bid)
        evaluated.append((key, bid, options))
    evaluated.sort(key=lambda item: item[0])
    return evaluated


def _search_actions(state: State, prob: dict, bays: list[Bay], fits: list[int],
                    bay_weights: list[float], w1: float, w2: float,
                    w3: float) -> list[State]:
    evaluated = _evaluated_pool(
        state, prob, bays, fits, bay_weights, w1, w2, w3,
        POOL, PLACE_BRANCH,
    )
    children = []
    for _key, _bid, options in evaluated[:BLOCK_BRANCH]:
        for _score, assignment in options:
            children.append(_insert(state, prob, assignment, w1, w3))
    return children


def _cheap_probe(state: State, prob: dict, bays: list[Bay], fits: list[int],
                 bay_weights: list[float], w1: float, w2: float,
                 w3: float) -> float:
    if PROBE == 0 or not state.remaining:
        return 0.0
    total = 0.0
    for _key, _bid, options in _evaluated_pool(
            state, prob, bays, fits, bay_weights, w1, w2, w3,
            min(POOL, PROBE), 1):
        total += max(0.0, options[0][0] - w2 * _z2(state.loads, bay_weights))
    return total


def _cheap_rank(state: State, prob: dict, bays: list[Bay], fits: list[int],
                bay_weights: list[float], w1: float, w2: float,
                w3: float) -> float:
    return (_partial(state, bay_weights, w2)
            + 0.45 * _cheap_probe(
                state, prob, bays, fits, bay_weights, w1, w2, w3))


def _signature(state: State) -> tuple:
    recent = tuple(
        (bid, state.assignments[bid]["bay_id"], state.assignments[bid]["orient_idx"])
        for bid in state.order[-4:]
    )
    load_order = tuple(sorted(range(len(state.loads)), key=state.loads.__getitem__))
    return recent, load_order


def _cheap_prune(states: list[State], width: int, prob: dict, bays: list[Bay],
                 fits: list[int], bay_weights: list[float], w1: float,
                 w2: float, w3: float) -> list[State]:
    scored = [
        (_cheap_rank(state, prob, bays, fits, bay_weights, w1, w2, w3), index, state)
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


def _rollout(state: State, policy: str, prob: dict, bays: list[Bay],
             fits: list[int], bay_weights: list[float], w1: float,
             w2: float, w3: float, deadline: float) -> State:
    trial = state.clone()
    while trial.remaining:
        if time.monotonic() >= deadline:
            break
        if policy == "edd":
            bid = min(trial.remaining, key=lambda item: (
                prob["blocks"][item]["due_date"],
                prob["blocks"][item]["processing_time"], item))
            options, _viable = _options(
                trial, prob, bays, bid, bay_weights, w1, w2, w3, 1)
        else:
            evaluated = _evaluated_pool(
                trial, prob, bays, fits, bay_weights, w1, w2, w3,
                min(POOL, 8), 1)
            _key, bid, options = evaluated[0]
        trial = _insert(trial, prob, options[0][1], w1, w3)
    return trial


def _force_complete(state: State, prob: dict, bays: list[Bay],
                    bay_weights: list[float], w1: float, w3: float) -> State:
    trial = state.clone()
    for bid in sorted(trial.remaining, key=lambda item: (
            prob["blocks"][item]["due_date"], item)):
        assignment = M._force_place_assign(bid, prob, bays, trial.schedules)
        trial = _insert(trial, prob, assignment, w1, w3)
    return trial


def _solution(state: State) -> tuple[dict, dict]:
    order_keys: dict[str, list[tuple[str, int]]] = {}
    for bid in state.order:
        assignment = state.assignments[bid]
        order_keys.setdefault(str(assignment["entry"]), []).append(("ENTRY", bid))
        order_keys.setdefault(str(assignment["exit"]), []).append(("EXIT", bid))
    solution = {"operations": M._build_operations(state.assignments, order_keys)}
    return solution, M.check_feasibility(_solution.prob, solution)


_solution.prob = {}  # type: ignore[attr-defined]


def construct(prob: dict, budget: float) -> tuple[dict, dict]:
    bays = [Bay.from_dict(data, index) for index, data in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][key]) for key in ("w1", "w2", "w3"))
    fits = [_fit_count(prob, bays, bid) for bid in range(len(prob["blocks"]))]
    initial = State(
        {}, [[] for _ in bays], [[] for _ in bays], [0.0] * len(bays),
        frozenset(range(len(prob["blocks"]))), 0.0, (),
    )
    _solution.prob = prob  # type: ignore[attr-defined]
    started = time.monotonic()
    deadline = started + budget
    rollout_deadline = deadline - 5.0
    beam = [initial]
    incumbent: tuple[float, dict, dict] | None = None
    depth = 0

    while depth < len(prob["blocks"]) and time.monotonic() < deadline - 8.0:
        step_count = min(MACRO, len(prob["blocks"]) - depth)
        local = beam
        for _step in range(step_count):
            expanded = []
            for state in local:
                expanded.extend(_search_actions(
                    state, prob, bays, fits, bay_weights, w1, w2, w3))
            if not expanded:
                break
            local = _cheap_prune(
                expanded, LOCAL_WIDTH, prob, bays, fits,
                bay_weights, w1, w2, w3)
        depth += step_count

        pilot_scored = []
        for index, state in enumerate(local):
            best_rollout = None
            for policy in ("critical", "edd"):
                if time.monotonic() >= rollout_deadline:
                    break
                complete = _rollout(
                    state, policy, prob, bays, fits, bay_weights,
                    w1, w2, w3, rollout_deadline)
                if complete.remaining:
                    continue
                solution, result = _solution(complete)
                if not result["feasible"]:
                    continue
                item = (result["objective"], solution, result, complete)
                if best_rollout is None or item[0] < best_rollout[0]:
                    best_rollout = item
                if incumbent is None or item[0] < incumbent[0]:
                    incumbent = item[:3]
            if best_rollout is not None:
                pilot_scored.append((best_rollout[0], index, state))

        if not pilot_scored:
            break
        pilot_scored.sort(key=lambda item: (item[0], item[1]))
        beam = [item[2] for item in pilot_scored[:BEAM]]
        if LOG:
            print(f"depth={depth:>3}/{len(prob['blocks'])} beam={len(beam)} "
                  f"pilot={pilot_scored[0][0]:,.0f} incumbent={incumbent[0]:,.0f} "
                  f"elapsed={time.monotonic() - started:.1f}s", flush=True)

    if incumbent is None:
        complete = _force_complete(
            beam[0], prob, bays, bay_weights, w1, w3)
        solution, result = _solution(complete)
        if not result["feasible"]:
            raise RuntimeError("pilot search produced no checker-feasible completion")
        incumbent = (result["objective"], solution, result)
    return incumbent[1], incumbent[2]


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
    construct_budget = min(CONSTRUCT_CAP, max(15.0, budget - 20.0))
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
