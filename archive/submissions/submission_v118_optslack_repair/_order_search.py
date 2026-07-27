"""Stage-2 ordering search over the fast exact decoder.

Population of complete decoded solutions (never anchored to any incumbent
pipeline solution -- seeds are generic orderings). Mutations: swaps,
relocations, subsequence reversals, and congestion-aware moves (pull a tardy
block earlier / push a same-bay on-time neighbor later, indices read from the
parent's own decode). Prefix caching: children decode from the parent's
checkpoint at the first changed position; parent-relative envelope pruning
kills clearly-dominated children early while a 5% slack keeps pay-early
gain-late mutants alive. Diversity: population slots keyed by distinct cost
bands; the global best is always re-scored by the authoritative checker at
the end.
"""

from __future__ import annotations

import os
import random
import time

import _v95_core as core
import baseline_greedy as bg
from _order_decoder import OrderDecoder, edd_order


_GUIDE_RATE = float(os.environ.get("OGC_ORDER_GUIDE_RATE", "0.05"))
_GUIDE_MIN_IMPROVEMENT = float(os.environ.get("OGC_ORDER_GUIDE_MIN_IMPROVEMENT",
                                              "0.02"))


class Individual:
    __slots__ = ("order", "cost", "ckpts", "env", "tardy")

    def __init__(self, order, cost, ckpts, env, tardy):
        self.order = order
        self.cost = cost
        self.ckpts = ckpts
        self.env = env
        self.tardy = tardy


def _tardy_positions(dec: OrderDecoder, order, st) -> list[int]:
    """Order positions of blocks that finished late in this decode, weighted
    targets for congestion-aware mutations."""
    pos = {b: k for k, b in enumerate(order)}
    out = []
    for b, a in st.assignments.items():
        if a["exit"] > dec.blocks[b]["due_date"]:
            out.append(pos[b])
    return sorted(out)


def _seed_orders(dec: OrderDecoder, rng) -> list[list[int]]:
    prob = dec.prob
    n = dec.n
    edd = edd_order(prob)
    slack = sorted(range(n), key=lambda b: (
        prob["blocks"][b]["due_date"] - prob["blocks"][b]["release_time"]
        - prob["blocks"][b]["processing_time"], prob["blocks"][b]["due_date"], b))
    release = sorted(range(n), key=lambda b: (
        prob["blocks"][b]["release_time"], prob["blocks"][b]["due_date"], b))
    workload = sorted(range(n), key=lambda b: (
        prob["blocks"][b]["due_date"], -prob["blocks"][b]["workload"], b))
    seeds = [edd, slack, release, workload]
    for _ in range(2):
        s = list(edd)
        for _ in range(n // 10):
            i, j = rng.sample(range(n), 2)
            s[i], s[j] = s[j], s[i]
        seeds.append(s)
    return seeds


def _schedule_first_order(prob: dict) -> list[int]:
    """Area-cumulative schedule relaxation used only as a rank guide."""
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
                if (width <= bay["width"] + 1e-6
                        and height <= bay["height"] + 1e-6):
                    areas.append(width * height)
            if areas:
                fitting.append((bay_id, min(areas)))
        if not fitting:
            fitting = [(max(range(len(bays)),
                            key=lambda j: block["bay_preferences"][j]), 0.0)]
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


def _guide_ranks(dec: OrderDecoder,
                 population: list[Individual]) -> list[dict[int, int]]:
    """Enable the fresh neighborhood only when its guide is already informative.

    This is a decoded, instance-local progress signal rather than an instance-id
    classifier. When it fails, the search below follows v110's original RNG and
    mutation path exactly.
    """
    schedule = core._order_schedule_first(dec.prob)
    matching = next((member for member in population
                     if member.order == schedule), None)
    if matching is None:
        _state, _ckpts, guide_cost, _placed, _env = dec.decode(schedule)
    else:
        guide_cost = matching.cost
    seed_best = min(member.cost for member in population)
    if guide_cost >= (1.0 - _GUIDE_MIN_IMPROVEMENT) * seed_best:
        print(f"[Decoder] fresh guide inactive: seed ratio="
              f"{guide_cost / seed_best:.3f}", flush=True)
        return []
    print(f"[Decoder] fresh guide active: seed ratio="
          f"{guide_cost / seed_best:.3f}", flush=True)
    return [{bid: index for index, bid in enumerate(order)}
            for order in (schedule,)]


def _relocate(order: list[int], source: int,
              destination: int) -> tuple[list[int], int]:
    child = list(order)
    block = child.pop(source)
    destination = max(0, min(len(child), destination))
    child.insert(destination, block)
    return child, min(source, destination)


def _mutate_classic(parent: Individual, n: int,
                    rng) -> tuple[list[int], int]:
    order = list(parent.order)
    kind = rng.random()
    if kind < 0.30 and parent.tardy:
        k = rng.choice(parent.tardy)
        new_k = max(0, k - rng.randint(1, max(2, k // 2 + 1)))
        b = order.pop(k)
        order.insert(new_k, b)
        return order, min(k, new_k)
    if kind < 0.45 and parent.tardy:
        k = rng.choice(parent.tardy)
        j = max(0, k - rng.randint(1, 12))
        order[k], order[j] = order[j], order[k]
        return order, min(k, j)
    if kind < 0.65:
        i, j = sorted(rng.sample(range(n), 2))
        order[i], order[j] = order[j], order[i]
        return order, i
    if kind < 0.85:
        k = rng.randrange(n)
        new_k = max(0, min(n - 1, k + rng.randint(-15, 15)))
        b = order.pop(k)
        order.insert(new_k, b)
        return order, min(k, new_k)
    i = rng.randrange(n - 3)
    j = min(n - 1, i + rng.randint(2, 12))
    order[i:j + 1] = reversed(order[i:j + 1])
    return order, i


def _mutate_guided(parent: Individual, rng,
                   guides: list[dict[int, int]]) -> tuple[list[int], int]:
    """Move one block halfway toward a schedule-relaxation rank."""
    current = {bid: index for index, bid in enumerate(parent.order)}
    guide = rng.choice(guides)
    movable = [bid for bid in parent.order
               if abs(current[bid] - guide[bid]) >= 2]
    if not movable:
        return _mutate_classic(parent, len(parent.order), rng)
    bid = rng.choice(movable)
    source = current[bid]
    destination = source + (guide[bid] - source) // 2
    return _relocate(parent.order, source, destination)


def _mutate(parent: Individual, n: int, rng,
            guides: list[dict[int, int]]) -> tuple[list[int], int]:
    """Classic moves plus correlated Or-opt and schedule-guided relocations."""
    if guides:
        if rng.random() < _GUIDE_RATE:
            return _mutate_guided(parent, rng, guides)
        if n >= 3 and rng.random() < 0.30:
            length = rng.choice((2, 3))
            if parent.tardy:
                source = max(0, min(n - length, rng.choice(parent.tardy)))
                destination = max(
                    0, source - rng.randint(1, max(2, source // 2 + 1)))
            else:
                source = rng.randrange(n - length + 1)
                destination = source + rng.randint(-15, 15)
            segment = parent.order[source:source + length]
            rest = parent.order[:source] + parent.order[source + length:]
            destination = max(0, min(len(rest), destination))
            return (rest[:destination] + segment + rest[destination:],
                    min(source, destination))
    return _mutate_classic(parent, n, rng)


def _accept(pop: list, child: "Individual") -> int:
    """Replace the worst slot when the child adds value: always when its cost
    band is new (diversity), else only when it beats the worst. Returns 1 on
    acceptance for the caller's counter."""
    worst_i = max(range(len(pop)), key=lambda i: pop[i].cost)
    novel = not any(abs(child.cost - x.cost) < 1.0 for x in pop)
    if novel or child.cost < pop[worst_i].cost - 1e-6:
        pop[worst_i] = child
        return 1
    return 0


def search(prob: dict, deadline: float, seed: int, dec: OrderDecoder | None = None,
           probe_at: float | None = None, baseline_obj: float | None = None,
           abandon_ratio: float | None = None):
    """Population ordering search until `deadline` (absolute time.monotonic()).
    Never anchored to any incumbent -- seeds are generic order heuristics.

    Observed-progress abandon check (req: use runtime search progress, never
    instance IDs or static classification): if `probe_at`/`baseline_obj`/
    `abandon_ratio` are all given, the search checks its OWN best internal
    cost the first time wall-clock reaches `probe_at`; if
    best.cost/baseline_obj >= abandon_ratio at that instant, the search stops
    immediately (as if `deadline` had already passed). This is a single
    continuous run -- a weak probe's progress is not discarded, it simply IS
    the final answer when abandoning; a strong probe continues gathering
    more evals toward `deadline` uninterrupted.

    Returns (best Individual, best checker result, abandoned: bool). `dec`
    may be passed in to reuse an already-built OrderDecoder (its geometry/
    candidate caches are read-only and instance-scoped, so sharing it across
    calls on the SAME instance is safe and avoids rebuilding the per-block
    fit tables)."""
    dec = dec or OrderDecoder(prob)
    rng = random.Random(seed)
    n = dec.n

    pop: list[Individual] = []
    for order in _seed_orders(dec, rng):
        st, ck, cost, _p, env = dec.decode(order, record_envelope=True)
        if cost < float("inf"):
            pop.append(Individual(order, cost, ck, env,
                                  _tardy_positions(dec, order, st)))
    pop.sort(key=lambda x: x.cost)
    best = pop[0]
    best_st = None
    guides = _guide_ranks(dec, pop)

    checked = probe_at is None
    abandoned = False
    while time.monotonic() < deadline:
        if not checked and time.monotonic() >= probe_at:
            checked = True
            if baseline_obj and best.cost / baseline_obj >= abandon_ratio:
                abandoned = True
                break
        parent = pop[rng.randrange(len(pop))]
        child_order, first_change = _mutate(parent, n, rng, guides)
        st, ck, cost, _p, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first_change,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        if cost < float("inf") and cost < parent.cost - 1e-6:
            child = Individual(child_order, cost, ck, env,
                               _tardy_positions(dec, child_order, st))
            _accept(pop, child)
            if cost < best.cost - 1e-6:
                best = child
                best_st = st

    if best_st is None:
        best_st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(best_st)
    print(f"[Decoder] search: best_internal={best.cost:,.0f} "
          f"checker={rc['objective']:,.0f} feasible={rc['feasible']} "
          f"abandoned={abandoned}", flush=True)
    return best, rc, abandoned
