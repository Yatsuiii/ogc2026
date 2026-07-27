"""Stable mutation search copied from the proven claude_decoder line.

This file keeps the older, fast search mechanics and swaps only the decoder.
Use DENSE_FUTURE_W>0 to enable the future-pressure construction score.
"""

from __future__ import annotations

import json
import os
import random
import sys
import time

from decoder import OrderDecoder, edd_order, load_instance


CHECKPOINTS = (15, 30, 60, 90, 120, 180, 240, 290)


class Individual:
    __slots__ = ("order", "cost", "ckpts", "env", "tardy")

    def __init__(self, order, cost, ckpts, env, tardy):
        self.order = order
        self.cost = cost
        self.ckpts = ckpts
        self.env = env
        self.tardy = tardy


def _tardy_positions(dec: OrderDecoder, order, st) -> list[int]:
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


def _segment_relocate(order: list[int], i: int, length: int, dest: int) -> tuple[list[int], int]:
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
    if rng.random() < 0.30:
        return _oropt_move(parent, n, rng)
    return _mutate_classic(parent, n, rng)


def _accept(pop: list, child: "Individual") -> int:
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
            rc = dec.objective_from_state(st)
            pop.append(Individual(order, rc["objective"], ck, env, _tardy_positions(dec, order, st)))
    pop.sort(key=lambda x: x.cost)
    best = pop[0]
    best_st = None

    evals = accepts = 0
    curves = []
    next_ck = 0
    while time.monotonic() < deadline:
        elapsed = budget_s - (deadline - time.monotonic())
        while next_ck < len(CHECKPOINTS) and CHECKPOINTS[next_ck] < budget_s and elapsed >= CHECKPOINTS[next_ck]:
            curves.append({"t": CHECKPOINTS[next_ck], "best": best.cost, "evals": evals})
            next_ck += 1

        parent = pop[rng.randrange(len(pop))]
        child_order, first_change = _mutate(parent, n, rng)
        st, ck, cost, _p, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first_change,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        evals += 1
        if cost == float("inf"):
            continue
        rc = dec.objective_from_state(st)
        if rc["objective"] >= parent.cost - 1e-6:
            continue
        child = Individual(child_order, rc["objective"], ck, env,
                           _tardy_positions(dec, child_order, st))
        accepted = _accept(pop, child)
        accepts += accepted
        if accepted and child.cost < best.cost - 1e-6:
            best = child
            best_st = st

    if best_st is None:
        best_st, _, _, _, _ = dec.decode(best.order)
    sol, frc = dec.check(best_st)
    cm = dec.cache_metrics()
    out = {
        "instance": name,
        "budget_s": budget_s,
        "seed": seed,
        "future_w": dec.future_w,
        "best_cost": frc["objective"],
        "feasible": frc["feasible"],
        "evals": evals,
        "accepts": accepts,
        "evals_per_sec": evals / max(1e-6, budget_s),
        "cache": cm,
        "checkpoints": curves,
    }
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"stable_{name}_fw{dec.future_w}_s{seed}.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2)
    print(
        f"FINAL {name}: best={frc['objective']:,.0f} feasible={frc['feasible']} "
        f"evals={evals} acc={accepts} eps={out['evals_per_sec']:.2f} "
        f"future_w={dec.future_w} cache_global={cm['global_resume_hits']}",
        flush=True,
    )
    if frc["feasible"]:
        sol_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"stable_best_{name}_fw{dec.future_w}_s{seed}.json")
        with open(sol_path, "w") as fh:
            json.dump(sol, fh, separators=(",", ":"))
    return out


if __name__ == "__main__":
    nm = sys.argv[1] if len(sys.argv) > 1 else "prob_38"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    sd = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    search(nm, budget, sd)
