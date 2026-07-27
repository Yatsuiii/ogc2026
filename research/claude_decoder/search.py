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

Usage: PYTHONHASHSEED=0 python3 search.py prob_27 [budget_s=120] [seed=1]
"""

from __future__ import annotations

import random
import sys
import time
import os

from decoder import OrderDecoder, edd_order, load_instance


# Disabled by default: crossover re-decodes from the root, so it must earn its
# cost against the prefix-cached mutation search before it can be considered.
_CROSSOVER_RATE = float(os.environ.get("DECODER_CROSSOVER_RATE", "0"))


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


def _segment_relocate(order: list[int], i: int, length: int,
                      dest: int) -> tuple[list[int], int]:
    """Or-opt move: remove order[i:i+length] and reinsert it at `dest` (an
    index into the order AFTER removal). Moves a small correlated run of
    blocks together in one step -- single-block relocate needs several
    lucky sequential draws to reach the same ordering."""
    seg = order[i:i + length]
    rest = order[:i] + order[i + length:]
    dest = max(0, min(len(rest), dest))
    return rest[:dest] + seg + rest[dest:], min(i, dest)


def _oropt_move(parent: Individual, n: int, rng) -> tuple[list[int], int]:
    length = rng.choice((2, 3))
    if parent.tardy:
        k = rng.choice(parent.tardy)
        i = max(0, min(n - length, k))
        dest = max(0, i - rng.randint(1, max(2, i // 2 + 1)))
    else:
        i = rng.randrange(n - length)
        dest = max(0, min(n - length, i + rng.randint(-15, 15)))
    return _segment_relocate(list(parent.order), i, length, dest)


def _mutate_classic(parent: Individual, n: int, rng) -> tuple[list[int], int]:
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


def _mutate(parent: Individual, n: int, rng) -> tuple[list[int], int]:
    """Returns (child_order, first_changed_index). 70% the original five-kind
    set (targeted tardy relocate/swap, random swap/relocate, reversal), 30%
    or-opt segment relocate -- fixed at 30%, NOT a tunable dial, see
    archive/workspaces/submission_claude_decoder_work/_order_search.py for the full-40 gate
    history (a 15% variant reshuffled all 40 instances' trajectories and
    made things worse, not better -- the mix probability desyncs a single
    sequential rng stream, it doesn't scale smoothly)."""
    if rng.random() < 0.30:
        return _oropt_move(parent, n, rng)
    return _mutate_classic(parent, n, rng)


def order_crossover(p1: list[int], p2: list[int], rng) -> list[int]:
    """Classic order crossover (OX) for permutation search: copy a random
    subsequence from p1 into the child at the same positions, then fill the
    rest in p2's relative order, skipping anything already placed. Combines
    structure from TWO different good orderings -- a move mutation alone can
    never make. Always decoded fresh (no checkpoint reuse): crossover changes
    most of the order, so a cached prefix rarely applies."""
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


def _try_crossover(dec: OrderDecoder, pop: list, rng):
    """One crossover attempt: pick two random parents, combine via OX, keep
    if it beats the worse parent. Returns (accepted: int, (child, st) or
    None if this candidate didn't improve on either parent)."""
    p1, p2 = rng.sample(pop, 2)
    child_order = order_crossover(p1.order, p2.order, rng)
    st, ck, cost, _p, env = dec.decode(child_order, record_envelope=True)
    if cost == float("inf") or cost >= max(p1.cost, p2.cost) - 1e-6:
        return 0, None
    child = Individual(child_order, cost, ck, env,
                       _tardy_positions(dec, child_order, st))
    accepted = _accept(pop, child)
    return accepted, (child, st)


def _try_mutation(dec: OrderDecoder, pop: list, n: int, rng):
    """One mutation attempt on a random pop member. Returns (accepted: int,
    (child, st) or None if this candidate didn't improve on its parent)."""
    parent = pop[rng.randrange(len(pop))]
    child_order, first_change = _mutate(parent, n, rng)
    st, ck, cost, _p, env = dec.decode(
        child_order, base_ckpts=parent.ckpts, resume_at=first_change,
        envelope=parent.env, env_slack=0.05, record_envelope=True)
    if cost == float("inf") or cost >= parent.cost - 1e-6:
        return 0, None
    child = Individual(child_order, cost, ck, env,
                       _tardy_positions(dec, child_order, st))
    accepted = _accept(pop, child)
    return accepted, (child, st)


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


def search(name: str, budget_s: float, seed: int):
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
    best_st = None
    print(f"{name}: seeds decoded, best {best.cost:,.0f}, "
          f"pop {[f'{x.cost / 1e6:.1f}M' for x in pop]}", flush=True)

    evals = accepts = 0
    last_log = time.monotonic()
    while time.monotonic() < deadline:
        if len(pop) >= 2 and rng.random() < _CROSSOVER_RATE:
            accepted, cand = _try_crossover(dec, pop, rng)
        else:
            accepted, cand = _try_mutation(dec, pop, n, rng)
        evals += 1
        accepts += accepted
        if cand is not None and cand[0].cost < best.cost - 1e-6:
            best, best_st = cand
        if time.monotonic() - last_log > 20:
            print(f"  t={budget_s - (deadline - time.monotonic()):.0f}s "
                  f"evals={evals} accepts={accepts} best={best.cost:,.0f} "
                  f"pop_spread={pop[0].cost / 1e6:.1f}M.."
                  f"{max(x.cost for x in pop) / 1e6:.1f}M", flush=True)
            last_log = time.monotonic()

    if best_st is None:
        best_st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(best_st)
    print(f"FINAL {name}: evals={evals} accepts={accepts} "
          f"best_internal={best.cost:,.0f} checker={rc['objective']:,.0f} "
          f"feasible={rc['feasible']} "
          f"Z1={rc['obj1']:.0f} Z2={rc['obj2']:.0f} Z3={rc['obj3']:.0f}",
          flush=True)
    if rc["feasible"]:
        _save_best(name, seed, sol)
    return best, rc


def _save_best(name: str, seed: int, sol: dict) -> None:
    import json
    import os
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       f"construct_{name}_s{seed}.json")
    with open(out, "w") as fh:
        json.dump(sol, fh, separators=(",", ":"))
    print(f"saved {out}", flush=True)


if __name__ == "__main__":
    nm = sys.argv[1] if len(sys.argv) > 1 else "prob_27"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    sd = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    search(nm, budget, sd)
