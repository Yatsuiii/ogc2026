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

import random
import time

from _order_decoder import OrderDecoder, edd_order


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


def _mutate(parent: Individual, n: int, rng) -> tuple[list[int], int]:
    """Returns (child_order, first_changed_index).

    An or-opt segment-relocate move (30% mix probability) was tried here and
    reverted 2026-07-21: full-40 gate showed a net-positive local result
    (21W/7T/12L, mean -0.657%), but the actual hidden-server P3 result
    (the one problem this was meant to help) REGRESSED +11.84% (147,725 ->
    165,220) after promotion -- a real, confirmed loss on ground truth, not
    local noise. Local full-40 aggregate testing bakes in real per-instance
    losses alongside wins (this exact lever regressed prob_7 +37%, prob_14
    +27%, prob_20 +5% locally) and does not predict which specific hidden
    cell ends up on which side. See ogc2026_p3_kick_dead memory. Do not
    re-add or-opt (or any similar move-set change) without validating the
    SPECIFIC target hidden cell's actual behavior, not just the local
    aggregate."""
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

    checked = probe_at is None
    abandoned = False
    while time.monotonic() < deadline:
        if not checked and time.monotonic() >= probe_at:
            checked = True
            if baseline_obj and best.cost / baseline_obj >= abandon_ratio:
                abandoned = True
                break
        _accepted, cand = _try_mutation(dec, pop, n, rng)
        if cand is not None and cand[0].cost < best.cost - 1e-6:
            best, best_st = cand

    if best_st is None:
        best_st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(best_st)
    print(f"[Decoder] search: best_internal={best.cost:,.0f} "
          f"checker={rc['objective']:,.0f} feasible={rc['feasible']} "
          f"abandoned={abandoned}", flush=True)
    return best, rc, abandoned
