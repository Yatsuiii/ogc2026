"""Test: does order-crossover (OX, classic permutation GA operator) beat
mutation-only population search on the stuck dense instances (prob_38-class)?

Mutation-only search (search.py) only ever perturbs ONE parent (swap/relocate/
reversal/tardy-targeted move) -- it can never combine structure from TWO
different good orderings. Order crossover can jump to genuinely new orderings
neither parent could reach via mutation alone, which is exactly the kind of
move that could escape a plateau. This is a different mechanism from anything
tried on this project so far (all prior closed axes operated on the LAYOUT via
CP-SAT/retime/reservation, not on combining two orders via a GA crossover
operator).

Isolated from the production search.py/decoder.py (which are mid a real
full-40 gate run in the background -- this script imports them read-only and
does not modify them).

Usage: PYTHONHASHSEED=0 python3 crossover_test.py prob_38 [budget_s=150] [seed=1]
"""

from __future__ import annotations

import random
import time

from decoder import OrderDecoder, load_instance
from search import Individual, _accept, _mutate, _seed_orders, _tardy_positions


def order_crossover(p1: list[int], p2: list[int], rng: random.Random) -> list[int]:
    """Classic OX: copy a random subsequence from p1 into the child at the
    same positions, then fill the rest, in p2's relative order, skipping
    anything already placed."""
    n = len(p1)
    i, j = sorted(rng.sample(range(n), 2))
    child: list[int | None] = [None] * n
    child[i:j + 1] = p1[i:j + 1]
    taken = set(p1[i:j + 1])
    fill_positions = [k for k in range(n) if child[k] is None]
    fill_values = [b for b in p2 if b not in taken]
    for pos, val in zip(fill_positions, fill_values):
        child[pos] = val
    return child  # type: ignore[return-value]


def run(name: str, budget_s: float, seed: int, use_crossover: bool):
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    rng = random.Random(seed)
    n = dec.n
    deadline = time.monotonic() + budget_s

    pop: list[Individual] = []
    for order in _seed_orders(dec, rng):
        st, ck, cost, _p, env = dec.decode(order, record_envelope=True)
        if cost < float("inf"):
            pop.append(Individual(order, cost, ck, env,
                                  _tardy_positions(dec, order, st)))
    pop.sort(key=lambda x: x.cost)
    best = pop[0]

    evals = crossovers = crossover_accepts = 0
    while time.monotonic() < deadline:
        if use_crossover and rng.random() < 0.25 and len(pop) >= 2:
            p1, p2 = rng.sample(pop, 2)
            child_order = order_crossover(p1.order, p2.order, rng)
            crossovers += 1
            st, ck, cost, _p, env = dec.decode(child_order, record_envelope=True)
            evals += 1
            if cost < float("inf") and cost < max(p1.cost, p2.cost) - 1e-6:
                child = Individual(child_order, cost, ck, env,
                                   _tardy_positions(dec, child_order, st))
                if _accept(pop, child):
                    crossover_accepts += 1
                if cost < best.cost - 1e-6:
                    best = child
            continue
        parent = pop[rng.randrange(len(pop))]
        child_order, first_change = _mutate(parent, n, rng)
        st, ck, cost, _p, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first_change,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        evals += 1
        if cost < float("inf") and cost < parent.cost - 1e-6:
            child = Individual(child_order, cost, ck, env,
                               _tardy_positions(dec, child_order, st))
            _accept(pop, child)
            if cost < best.cost - 1e-6:
                best = child

    st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(st)
    tag = "crossover+mutation" if use_crossover else "mutation-only"
    print(f"{name} [{tag}]: evals={evals} crossovers={crossovers} "
          f"crossover_accepts={crossover_accepts} best_internal={best.cost:,.0f} "
          f"checker={rc['objective']:,.0f} feasible={rc['feasible']}", flush=True)
    return rc["objective"] if rc["feasible"] else None


if __name__ == "__main__":
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_38"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 150.0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    print(f"=== {name}, budget={budget}s, seed={seed} ===")
    baseline_obj = run(name, budget, seed, use_crossover=False)
    cross_obj = run(name, budget, seed, use_crossover=True)
    if baseline_obj and cross_obj:
        d = cross_obj - baseline_obj
        print(f"crossover vs mutation-only: {d:+,.0f} "
              f"({d / baseline_obj * 100:+.2f}%)")
