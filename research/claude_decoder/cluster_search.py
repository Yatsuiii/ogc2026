"""Conflict-cluster mutation search over the exact fast order decoder.

Unlike the production search's swaps and contiguous Or-opt moves, this operator
pulls a tardy block together with its temporally overlapping same-bay blockers.
The group is non-contiguous in permutation space, which makes this a distinct
constructive neighborhood while retaining the exact decoder and checker.

Usage: python3 cluster_search.py prob_40 [budget_s=90] [seed=1]
"""

from __future__ import annotations

import random
import sys
import time

from decoder import OrderDecoder, load_instance
from search import Individual, _mutate, _seed_orders, _tardy_positions


class ClusterIndividual(Individual):
    __slots__ = ("groups",)


def _clusters(dec: OrderDecoder, order: list[int], state) -> list[list[int]]:
    """Return compact blocker groups rooted at late blocks in ``state``."""
    pos = {bid: idx for idx, bid in enumerate(order)}
    groups: list[list[int]] = []
    for root, a in state.assignments.items():
        due = dec.blocks[root]["due_date"]
        if a["exit"] <= due:
            continue
        bay = a["bay_id"]
        lo, hi = a["entry"], a["exit"]
        neighbors: list[tuple[float, int]] = []
        for other, oa in state.assignments.items():
            if other == root or oa["bay_id"] != bay:
                continue
            overlap = max(0.0, min(hi, oa["exit"]) - max(lo, oa["entry"]))
            before_gap = max(0.0, lo - oa["exit"])
            after_gap = max(0.0, oa["entry"] - hi)
            # Exact overlap is strongest; near predecessor/successor still matters
            # because its placement shifts the crane corridor around the root.
            proximity = overlap + 0.15 * max(0.0, dec.blocks[root]["processing_time"]
                                             - min(before_gap, after_gap))
            if proximity > 0:
                neighbors.append((-proximity, other))
        neighbors.sort()
        members = [root] + [bid for _score, bid in neighbors[:5]]
        members.sort(key=pos.__getitem__)
        if len(members) >= 2:
            groups.append(members)
    return groups


def _cluster_move(order: list[int], groups: list[list[int]], rng: random.Random):
    """Move one scattered conflict group earlier while retaining its order."""
    if not groups:
        return None
    group = rng.choice(groups)
    positions = {bid: idx for idx, bid in enumerate(order)}
    first = min(positions[bid] for bid in group)
    # The root is tardy: force a meaningful earlier move, not a nearby shuffle.
    dest = rng.randrange(0, max(1, first))
    selected = set(group)
    kept = [bid for bid in order if bid not in selected]
    out = kept[:dest] + group + kept[dest:]
    return out, min(first, dest)


def _make_individual(dec: OrderDecoder, order, state, ckpts, cost, env):
    ind = ClusterIndividual(order, cost, ckpts, env,
                            _tardy_positions(dec, order, state))
    ind.groups = _clusters(dec, order, state)
    return ind


def _decode_individual(dec, order, **kwargs):
    state, ckpts, cost, placed, env = dec.decode(order, record_envelope=True, **kwargs)
    if placed != dec.n or cost == float("inf"):
        return None
    return _make_individual(dec, order, state, ckpts, cost, env), state


def search(name: str, budget_s: float, seed: int):
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    rng = random.Random(seed)
    population = []
    for order in _seed_orders(dec, rng):
        result = _decode_individual(dec, order)
        if result is not None:
            population.append(result)
    population.sort(key=lambda pair: pair[0].cost)
    best, best_state = population[0]
    deadline = time.monotonic() + budget_s
    cluster_attempts = classic_attempts = accepts = 0

    while time.monotonic() < deadline:
        parent, _parent_state = population[rng.randrange(len(population))]
        move = _cluster_move(parent.order, getattr(parent, "groups", []), rng)
        if move is None or rng.random() < 0.35:
            child_order, first = _mutate(parent, dec.n, rng)
            classic_attempts += 1
        else:
            child_order, first = move
            cluster_attempts += 1
        result = _decode_individual(
            dec, child_order, base_ckpts=parent.ckpts, resume_at=first,
            envelope=parent.env, env_slack=0.12)
        if result is None:
            continue
        child, child_state = result
        if child.cost >= parent.cost - 1e-6:
            continue
        worst = max(range(len(population)), key=lambda i: population[i][0].cost)
        if child.cost < population[worst][0].cost - 1e-6:
            population[worst] = (child, child_state)
            accepts += 1
        if child.cost < best.cost:
            best, best_state = child, child_state

    _solution, rc = dec.check(best_state)
    print(f"FINAL {name}: checker={rc['objective']:,.0f} feasible={rc['feasible']} "
          f"cluster_attempts={cluster_attempts} classic_attempts={classic_attempts} "
          f"accepts={accepts} groups={len(getattr(best, 'groups', []))}")
    return rc


if __name__ == "__main__":
    instance = sys.argv[1] if len(sys.argv) > 1 else "prob_40"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 90.0
    rng_seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    search(instance, budget, rng_seed)
