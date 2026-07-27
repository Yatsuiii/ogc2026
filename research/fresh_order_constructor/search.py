"""Independent from-empty construction-order search.

This experiment never reads a pipeline incumbent.  Its state is a permutation of
block ids, decoded from an empty yard by the exact compiled order decoder.  The
population starts from materially different basins: EDD, release, and a corrected
schedule-first relaxation, plus two secondary orderings.

Usage:
    PYTHONHASHSEED=0 python3 search.py prob_31 120 1

``prob_26`` is the hidden-P2 proxy and is deliberately excluded.  Set
``FRESH_ALLOW_P26=1`` only for a diagnostic run; this constructor must never take
time from the access arm that produced the P2 result.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import random
import sys
import time

HERE = Path(__file__).resolve().parent
DECODER_DIR = HERE.parent / "claude_decoder"
sys.path.insert(0, str(DECODER_DIR))

from decoder import OrderDecoder, edd_order, load_instance  # noqa: E402
import _v95_core as M  # noqa: E402
import baseline_greedy as bg  # noqa: E402


LOG_INTERVAL = float(os.environ.get("FRESH_LOG_INTERVAL", "20"))
POPULATION_SIZE = int(os.environ.get("FRESH_POPULATION", "6"))
GUIDE_RATE = float(os.environ.get("FRESH_GUIDE_RATE", "0.10"))


@dataclass(slots=True)
class Individual:
    order: list[int]
    cost: float
    checkpoints: list
    envelope: list | None
    tardy_positions: list[int]


def _schedule_first_order(prob: dict) -> list[int]:
    """Area-cumulative schedule relaxation used only to generate an ordering.

    The inherited `_order_schedule_first` compares bbox width with bay area. This
    corrected implementation uses bbox area, preserving dimensional consistency.
    """
    blocks = prob["blocks"]
    bays = prob["bays"]
    capacities = [bay["width"] * bay["height"] for bay in bays]
    horizon = (max(block["due_date"] for block in blocks)
               + max(block["processing_time"] for block in blocks) + 2)
    usage = [[0.0] * horizon for _ in bays]
    relaxed_entry: dict[int, int] = {}
    for bid in edd_order(prob):
        block = blocks[bid]
        fitting: list[tuple[int, float]] = []
        for bay_id, bay in enumerate(bays):
            areas = []
            for orient in range(len(block["shape"])):
                left, bottom, right, top = bg._block_bbox(block, orient)
                width, height = right - left, top - bottom
                if width <= bay["width"] + 1e-6 and height <= bay["height"] + 1e-6:
                    areas.append(width * height)
            if areas:
                fitting.append((bay_id, min(areas)))
        if not fitting:
            fitting = [(max(range(len(bays)),
                            key=lambda bay_id: block["bay_preferences"][bay_id]), 0.0)]
        bay_id, footprint = max(
            fitting,
            key=lambda item: (block["bay_preferences"][item[0]], -item[1]),
        )
        entry = int(block["release_time"])
        duration = int(block["processing_time"])
        while entry + duration < horizon and any(
            usage[bay_id][tick] + footprint > capacities[bay_id]
            for tick in range(entry, entry + duration)
        ):
            entry += 1
        for tick in range(entry, min(entry + duration, horizon)):
            usage[bay_id][tick] += footprint
        relaxed_entry[bid] = entry
    return sorted(range(len(blocks)), key=lambda bid: (
        relaxed_entry[bid], blocks[bid]["due_date"], bid))


def seed_orders(prob: dict) -> dict[str, list[int]]:
    """Return the three required, deterministic and distinct seed lineages."""
    blocks = prob["blocks"]
    return {
        "edd": edd_order(prob),
        "release": sorted(
            range(len(blocks)),
            key=lambda bid: (blocks[bid]["release_time"],
                             blocks[bid]["due_date"], bid),
        ),
        "schedule_first": M._order_schedule_first(prob),
    }


def _tardy_positions(decoder: OrderDecoder, order: list[int], state) -> list[int]:
    positions = {bid: index for index, bid in enumerate(order)}
    return sorted(
        positions[bid]
        for bid, assignment in state.assignments.items()
        if assignment["exit"] > decoder.blocks[bid]["due_date"]
    )


def _decode(decoder: OrderDecoder, order: list[int], parent: Individual | None = None,
            first_change: int = 0) -> tuple[Individual | None, object | None]:
    kwargs = {"record_envelope": True}
    if parent is not None:
        kwargs.update(
            base_ckpts=parent.checkpoints,
            resume_at=first_change,
            envelope=parent.envelope,
            env_slack=0.05,
        )
    state, checkpoints, cost, _placed, envelope = decoder.decode(order, **kwargs)
    if cost == float("inf"):
        return None, None
    return Individual(order, cost, checkpoints, envelope,
                      _tardy_positions(decoder, order, state)), state


def _relocate(order: list[int], source: int, destination: int) -> tuple[list[int], int]:
    child = list(order)
    block = child.pop(source)
    destination = max(0, min(len(child), destination))
    child.insert(destination, block)
    return child, min(source, destination)


def _mutate_classic(parent: Individual, rng: random.Random) -> tuple[list[int], int]:
    """Five ordering moves, biased toward unresolved tardy blocks."""
    n = len(parent.order)
    roll = rng.random()
    if parent.tardy_positions and roll < 0.30:
        source = rng.choice(parent.tardy_positions)
        span = max(2, source // 2 + 1)
        return _relocate(parent.order, source,
                         max(0, source - rng.randint(1, span)))
    if parent.tardy_positions and roll < 0.45:
        source = rng.choice(parent.tardy_positions)
        other = max(0, source - rng.randint(1, 12))
        child = list(parent.order)
        child[source], child[other] = child[other], child[source]
        return child, min(source, other)
    if roll < 0.65:
        left, right = sorted(rng.sample(range(n), 2))
        child = list(parent.order)
        child[left], child[right] = child[right], child[left]
        return child, left
    if roll < 0.85:
        source = rng.randrange(n)
        return _relocate(parent.order, source, source + rng.randint(-15, 15))
    left = rng.randrange(max(1, n - 3))
    right = min(n, left + rng.randint(2, min(12, n - left)))
    child = list(parent.order)
    child[left:right] = reversed(child[left:right])
    return child, left


def _mutate_guided(parent: Individual, rng: random.Random,
                   guide_ranks: list[dict[int, int]]) -> tuple[list[int], int]:
    """Move one block toward its rank in a schedule-first relaxation."""
    order = parent.order
    current = {bid: index for index, bid in enumerate(order)}
    guide = rng.choice(guide_ranks)
    movable = [bid for bid in order if abs(current[bid] - guide[bid]) >= 2]
    if not movable:
        return _mutate_classic(parent, rng)
    bid = rng.choice(movable)
    source = current[bid]
    target = guide[bid]
    # A half-step preserves useful structure in the decoded parent while still
    # injecting the schedule-first ordering signal.
    destination = source + (target - source) // 2
    return _relocate(order, source, destination)


def _mutate(parent: Individual, rng: random.Random,
            guide_ranks: list[dict[int, int]]) -> tuple[list[int], int]:
    """Search complete orderings with classic and correlated Or-opt moves."""
    n = len(parent.order)
    if guide_ranks and rng.random() < GUIDE_RATE:
        return _mutate_guided(parent, rng, guide_ranks)
    if n >= 3 and rng.random() < 0.30:
        length = rng.choice((2, 3))
        if parent.tardy_positions:
            source = max(0, min(n - length, rng.choice(parent.tardy_positions)))
            destination = max(0, source - rng.randint(1, max(2, source // 2 + 1)))
        else:
            source = rng.randrange(n - length + 1)
            destination = source + rng.randint(-15, 15)
        segment = parent.order[source:source + length]
        rest = parent.order[:source] + parent.order[source + length:]
        destination = max(0, min(len(rest), destination))
        return (rest[:destination] + segment + rest[destination:],
                min(source, destination))
    return _mutate_classic(parent, rng)


def _accept_population(population: list[Individual], child: Individual) -> bool:
    """Retain useful cost-band diversity in one globally competing population."""
    worst_index = max(range(len(population)),
                      key=lambda index: population[index].cost)
    novel = not any(abs(child.cost - member.cost) < 1.0 for member in population)
    if novel or child.cost < population[worst_index].cost - 1e-6:
        population[worst_index] = child
        return True
    return False


def _initial_orders(problem: dict, rng: random.Random) -> list[list[int]]:
    blocks = problem["blocks"]
    required = seed_orders(problem)
    slack = sorted(range(len(blocks)), key=lambda bid: (
        blocks[bid]["due_date"] - blocks[bid]["release_time"]
        - blocks[bid]["processing_time"], blocks[bid]["due_date"], bid))
    workload = sorted(range(len(blocks)), key=lambda bid: (
        blocks[bid]["due_date"], -blocks[bid]["workload"], bid))
    # Keep the proven decoder search's six seeds intact. Both schedule-first
    # relaxations compete for a population slot, but cannot dilute the search
    # when their decoded result is weak.
    orders = [required["edd"], slack, required["release"], workload]
    for _ in range(2):
        perturbed = list(required["edd"])
        for _ in range(max(1, len(blocks) // 10)):
            left, right = rng.sample(range(len(blocks)), 2)
            perturbed[left], perturbed[right] = perturbed[right], perturbed[left]
        orders.append(perturbed)
    return orders


def _guard(name: str) -> None:
    if name == "prob_26" and os.environ.get("FRESH_ALLOW_P26") != "1":
        raise SystemExit(
            "PROTECTED prob_26: fresh ordering search is disabled so it cannot "
            "consume hidden-P2/access-arm time. Set FRESH_ALLOW_P26=1 for diagnostics."
        )


def search(name: str, budget_s: float, seed: int) -> tuple[dict, dict]:
    _guard(name)
    problem = load_instance(name)
    decoder = OrderDecoder(problem)
    rng = random.Random(seed)

    population: list[Individual] = []
    best_state = None
    state_by_order: dict[tuple[int, ...], object] = {}
    active_orders = _initial_orders(problem, rng)
    guides = [seed_orders(problem)["schedule_first"],
              _schedule_first_order(problem)]
    all_orders = active_orders + guides
    for order in all_orders:
        individual, state = _decode(decoder, order)
        if individual is None:
            continue
        population.append(individual)
        state_by_order[tuple(order)] = state
    if not population:
        raise RuntimeError("all from-empty seed orderings were infeasible")

    population.sort(key=lambda item: item.cost)
    best = population[0]
    best_state = state_by_order[tuple(best.order)]
    required_costs = []
    for seed_name, order in seed_orders(problem).items():
        member = next(item for item in population if item.order == order)
        required_costs.append(f"{seed_name}={member.cost:,.0f}")
    print(f"{name}: fresh seeds {', '.join(required_costs)}; "
          f"population_best={best.cost:,.0f}", flush=True)
    active_keys = {tuple(order) for order in active_orders}
    population = [item for item in population
                  if tuple(item.order) in active_keys][:POPULATION_SIZE]
    guide_ranks = [{bid: index for index, bid in enumerate(order)}
                   for order in guides]

    deadline = time.monotonic() + budget_s
    last_log = time.monotonic()
    evaluations = accepts = 0
    while time.monotonic() < deadline:
        parent = population[rng.randrange(len(population))]
        child_order, first_change = _mutate(parent, rng, guide_ranks)
        child, state = _decode(decoder, child_order, parent, first_change)
        evaluations += 1
        if child is None or child.cost >= parent.cost - 1e-6:
            continue
        if _accept_population(population, child):
            accepts += 1
        if child.cost < best.cost - 1e-6:
            best, best_state = child, state
        now = time.monotonic()
        if now - last_log >= LOG_INTERVAL:
            print(f"  t={budget_s - max(0.0, deadline - now):.0f}s "
                  f"best={best.cost:,.0f} evals={evaluations} accepts={accepts} "
                  f"spread={min(x.cost for x in population) / 1e6:.2f}M.."
                  f"{max(x.cost for x in population) / 1e6:.2f}M", flush=True)
            last_log = now

    if best_state is None:
        _best, best_state = _decode(decoder, best.order)
    solution, result = decoder.check(best_state)
    print(f"FINAL {name}: evals={evaluations} accepts={accepts} "
          f"internal={best.cost:,.0f} checker={result['objective']:,.0f} "
          f"feasible={result['feasible']} Z1={result['obj1']:.0f} "
          f"Z2={result['obj2']:.0f} Z3={result['obj3']:.0f}", flush=True)
    return solution, result


def _save(name: str, seed: int, solution: dict) -> Path:
    output = HERE / f"fresh_{name}_s{seed}.json"
    with output.open("w", encoding="utf-8") as handle:
        json.dump(solution, handle, separators=(",", ":"))
    return output


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_31"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    solution, result = search(name, budget, seed)
    if result["feasible"]:
        print(f"saved {_save(name, seed, solution)}", flush=True)


if __name__ == "__main__":
    main()
