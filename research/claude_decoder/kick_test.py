"""Test: does a stagnation-triggered double-bridge kick (classic ILS 4-opt
perturbation) beat mutation-only population search on the small dense cluster
(prob_13/20-class) -- the local analog identified for hidden P3 (currently
147,725 vs known optimum 81,620, an 81% gap)?

Different mechanism from the already-rejected order-crossover: a kick applies
ONE strong, structured perturbation to the single best-so-far individual (not
a recombination of two parents), only when the population has stopped
improving for a while. This is the standard ILS pattern (double-bridge is the
canonical TSP/permutation kick because it cannot be undone by any single
2-opt-like local move, unlike random segment shuffles).

Isolated from production search.py/decoder.py -- imports them read-only.

Usage: PYTHONHASHSEED=0 python3 kick_test.py prob_13 [budget_s=150] [seed=1]
"""

from __future__ import annotations

import random
import time

from decoder import OrderDecoder, load_instance
from search import Individual, _accept, _mutate, _seed_orders, _tardy_positions


def double_bridge(order: list[int], rng: random.Random) -> list[int]:
    """Classic double-bridge 4-opt kick: cut into 4 segments A B C D, splice
    back as A C B D. Cannot be reached by any single swap/relocate/reversal
    move, so it escapes local optima those mutations get stuck in."""
    n = len(order)
    cuts = sorted(rng.sample(range(1, n), 3))
    p1, p2, p3 = cuts
    a, b, c, d = order[:p1], order[p1:p2], order[p2:p3], order[p3:]
    return a + c + b + d


def run(name: str, budget_s: float, seed: int, use_kick: bool, stagnate_evals: int = 100):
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

    evals = kicks = kick_accepts = since_improve = 0
    while time.monotonic() < deadline:
        if use_kick and since_improve >= stagnate_evals:
            child_order = double_bridge(best.order, rng)
            kicks += 1
            st, ck, cost, _p, env = dec.decode(child_order, record_envelope=True)
            evals += 1
            since_improve = 0
            if cost < float("inf"):
                child = Individual(child_order, cost, ck, env,
                                   _tardy_positions(dec, child_order, st))
                if _accept(pop, child):
                    kick_accepts += 1
                if cost < best.cost - 1e-6:
                    best = child
            continue
        parent = pop[rng.randrange(len(pop))]
        child_order, first_change = _mutate(parent, n, rng)
        st, ck, cost, _p, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first_change,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        evals += 1
        since_improve += 1
        if cost < float("inf") and cost < parent.cost - 1e-6:
            child = Individual(child_order, cost, ck, env,
                               _tardy_positions(dec, child_order, st))
            _accept(pop, child)
            if cost < best.cost - 1e-6:
                best = child
                since_improve = 0

    st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(st)
    tag = "kick+mutation" if use_kick else "mutation-only"
    print(f"{name} [{tag}]: evals={evals} kicks={kicks} "
          f"kick_accepts={kick_accepts} best_internal={best.cost:,.0f} "
          f"checker={rc['objective']:,.0f} feasible={rc['feasible']}", flush=True)
    return rc["objective"] if rc["feasible"] else None


if __name__ == "__main__":
    import sys
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_13"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 150.0
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    print(f"=== {name}, budget={budget}s, seed={seed} ===")
    baseline_obj = run(name, budget, seed, use_kick=False)
    kick_obj = run(name, budget, seed, use_kick=True)
    if baseline_obj and kick_obj:
        d = kick_obj - baseline_obj
        print(f"kick vs mutation-only: {d:+,.0f} ({d / baseline_obj * 100:+.2f}%)")
