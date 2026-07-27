"""Test: does an or-opt segment-relocate mutation (move a contiguous run of
2-3 blocks together, not just one) add real headroom over the existing
five-kind mutation set (targeted tardy relocate/swap, random swap/relocate,
reversal)?

Motivated by the P3 local-analog work: double-bridge kicks (kick_test.py)
were tested and rejected -- a disruptive single perturbation of the
incumbent consistently lost via the population's novelty-acceptance rule
admitting bad-but-different orders. This is a different kind of change:
instead of fighting the existing accept-only-if-better-or-novel dynamic with
an external kick, it ADDS a new candidate-generating move that works WITHIN
it -- a genuine gap in the existing neighborhood (relocate moves exactly one
block; or-opt moves a whole small correlated group in one step, which
single-block relocate needs multiple lucky sequential draws to reach).

Isolated from production search.py/decoder.py -- imports them read-only.

Usage: PYTHONHASHSEED=0 python3 oropt_test.py prob_13 [budget_s=300] [seed=1]
"""

from __future__ import annotations

import random
import time

from decoder import OrderDecoder, load_instance
from search import Individual, _accept, _mutate, _seed_orders, _tardy_positions


def _segment_relocate(order: list[int], i: int, length: int,
                      dest: int) -> tuple[list[int], int]:
    """Remove order[i:i+length] and reinsert it at `dest` (index into the
    order AFTER removal). Returns (new_order, first_changed_index)."""
    seg = order[i:i + length]
    rest = order[:i] + order[i + length:]
    dest = max(0, min(len(rest), dest))
    new_order = rest[:dest] + seg + rest[dest:]
    return new_order, min(i, dest)


def _mutate_oropt(parent: Individual, n: int, rng: random.Random) -> tuple[list[int], int]:
    """Existing five-kind mutation set (70%), plus a 6th (30%): or-opt
    segment relocate -- move a random 2-3-block run earlier when the parent
    has tardy blocks, else to a random nearby position."""
    if rng.random() < 0.70:
        return _mutate(parent, n, rng)
    length = rng.choice((2, 3))
    if parent.tardy:
        k = rng.choice(parent.tardy)
        i = max(0, min(n - length, k))
        dest = max(0, i - rng.randint(1, max(2, i // 2 + 1)))
    else:
        i = rng.randrange(n - length)
        dest = max(0, min(n - length, i + rng.randint(-15, 15)))
    return _segment_relocate(list(parent.order), i, length, dest)


def run(name: str, budget_s: float, seed: int, use_oropt: bool):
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

    evals = accepts = 0
    mutate_fn = _mutate_oropt if use_oropt else _mutate
    while time.monotonic() < deadline:
        parent = pop[rng.randrange(len(pop))]
        child_order, first_change = mutate_fn(parent, n, rng)
        st, ck, cost, _p, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first_change,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        evals += 1
        if cost < float("inf") and cost < parent.cost - 1e-6:
            child = Individual(child_order, cost, ck, env,
                               _tardy_positions(dec, child_order, st))
            if _accept(pop, child):
                accepts += 1
            if cost < best.cost - 1e-6:
                best = child

    st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(st)
    tag = "oropt+mutation" if use_oropt else "mutation-only"
    print(f"{name} [{tag}]: evals={evals} accepts={accepts} "
          f"best_internal={best.cost:,.0f} checker={rc['objective']:,.0f} "
          f"feasible={rc['feasible']}", flush=True)
    return rc["objective"] if rc["feasible"] else None


if __name__ == "__main__":
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_13"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    print(f"=== {name}, budget={budget}s, seed={seed} ===")
    baseline_obj = run(name, budget, seed, use_oropt=False)
    oropt_obj = run(name, budget, seed, use_oropt=True)
    if baseline_obj and oropt_obj:
        d = oropt_obj - baseline_obj
        print(f"oropt vs mutation-only: {d:+,.0f} ({d / baseline_obj * 100:+.2f}%)")
