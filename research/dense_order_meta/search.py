"""Dense-order population search over the exact cached decoder.

This search is deliberately more global than the earlier claude_decoder line:

- population of full orderings from multiple seed families;
- basin signatures from realized bay-assignment trajectory + tardy set + edge hash;
- large order operators (destroy/reinsert, component swap, window shuffle,
  large perturbation) in addition to local critical-block pulls;
- adaptive operator selection by measured checker-backed gain per wall second.

Usage:
  PYTHONHASHSEED=0 python3 search.py prob_38 [budget_s=120] [seed=1]
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import time
from dataclasses import dataclass

from decoder import M, OrderDecoder, edd_order, load_instance


CHECKPOINTS = (15, 30, 60, 90, 120, 180, 240, 290)
POP_SIZE = int(os.environ.get("DENSE_POP_SIZE", "12"))
MAX_SEEDS = int(os.environ.get("DENSE_MAX_SEEDS", "12"))


def _hash_seq(vals) -> int:
    h = 0x9E3779B185EBCA87
    for v in vals:
        h = (h * 0x100000001B3 + int(v) + 0x9E3779B97F4A7C15) & ((1 << 64) - 1)
    return h


@dataclass
class Individual:
    order: list[int]
    cost: float
    internal: float
    ckpts: list
    env: list
    tardy_positions: list[int]
    tardy_blocks: list[int]
    tardy_weights: list[float]
    bay_of: list[int]
    entry_of: list[int]
    exit_of: list[int]
    signature: tuple[int, int, int]
    source: str
    validated: bool = False


@dataclass
class OperatorStat:
    attempts: int = 0
    accepts: int = 0
    gain: float = 0.0
    spent: float = 0.0

    def score(self) -> float:
        if self.attempts == 0:
            return 1.0
        explore = 0.35 / math.sqrt(self.attempts)
        return max(1e-6, self.gain / max(1e-6, self.spent)) + explore


def _seed_orders(dec: OrderDecoder, rng: random.Random) -> list[tuple[str, list[int]]]:
    prob = dec.prob
    n = dec.n
    blocks = prob["blocks"]
    scarcity = [len(dec.fits[b]) for b in range(n)]
    schedule_first = M._order_schedule_first(prob)
    seeds = [
        ("edd", edd_order(prob)),
        ("slack", sorted(range(n), key=lambda b: (
            blocks[b]["due_date"] - blocks[b]["release_time"] - blocks[b]["processing_time"],
            blocks[b]["due_date"], b))),
        ("release", sorted(range(n), key=lambda b: (
            blocks[b]["release_time"], blocks[b]["due_date"], b))),
        ("schedule_first", schedule_first),
        ("proc_pressure", sorted(range(n), key=lambda b: (
            blocks[b]["due_date"], -blocks[b]["processing_time"], -blocks[b]["workload"], b))),
        ("scarcity", sorted(range(n), key=lambda b: (
            scarcity[b], blocks[b]["due_date"], -blocks[b]["workload"], b))),
        ("workload_release", sorted(range(n), key=lambda b: (
            blocks[b]["release_time"], -blocks[b]["workload"], blocks[b]["due_date"], b))),
    ]
    base = edd_order(prob)
    for mix_id in range(max(0, MAX_SEEDS - len(seeds))):
        order = list(base)
        span = max(4, n // 8)
        for _ in range(max(4, n // 12)):
            i = rng.randrange(n)
            j = max(0, min(n - 1, i + rng.randint(-span, span)))
            order[i], order[j] = order[j], order[i]
        seeds.append((f"mix{mix_id+1}", order))
    return seeds[:MAX_SEEDS]


def _make_individual(dec: OrderDecoder, order, st, ck, internal, env, source: str,
                     validate: bool = False) -> Individual:
    pos = {b: i for i, b in enumerate(order)}
    n = dec.n
    blocks = dec.blocks
    tardy_positions = []
    tardy_blocks = []
    tardy_weights = []
    bay_of = [-1] * n
    entry_of = [0] * n
    exit_of = [0] * n
    for b, a in st.assignments.items():
        bay_of[b] = a["bay_id"]
        entry_of[b] = a["entry"]
        exit_of[b] = a["exit"]
        tard = max(0.0, a["exit"] - blocks[b]["due_date"])
        if tard > 0:
            tardy_positions.append(pos[b])
            tardy_blocks.append(b)
            tardy_weights.append(tard * dec.w1 + blocks[b]["workload"])
    edge_hash = _hash_seq(((order[i] + 1) * 257 + (order[i + 1] + 1))
                          for i in range(len(order) - 1))
    bay_hash = _hash_seq((bay_of[b] + 1) * 257 + (b + 1) for b in order[: min(96, n)])
    tardy_hash = _hash_seq(sorted(tardy_blocks)[:48] + [len(tardy_blocks)])
    rc = dec.objective_from_state(st)
    validated = False
    if validate:
        _sol, frc = dec.check(st)
        if not frc["feasible"]:
            raise RuntimeError(f"decoder produced infeasible solution for {source}")
        if abs(frc["objective"] - rc["objective"]) > 1e-6:
            raise RuntimeError(f"objective drift for {source}: fast={rc['objective']} full={frc['objective']}")
        validated = True
    return Individual(
        order=list(order),
        cost=float(rc["objective"]),
        internal=float(internal),
        ckpts=ck,
        env=env or [],
        tardy_positions=sorted(tardy_positions),
        tardy_blocks=tardy_blocks,
        tardy_weights=tardy_weights,
        bay_of=bay_of,
        entry_of=entry_of,
        exit_of=exit_of,
        signature=(edge_hash, bay_hash, tardy_hash),
        source=source,
        validated=validated,
    )


def _pick_weighted_tardy(parent: Individual, rng: random.Random) -> tuple[int, int]:
    if not parent.tardy_blocks:
        k = rng.randrange(len(parent.order))
        return parent.order[k], k
    idx = rng.choices(range(len(parent.tardy_blocks)),
                      weights=parent.tardy_weights, k=1)[0]
    b = parent.tardy_blocks[idx]
    return b, parent.order.index(b)


def _segment_relocate(order: list[int], i: int, length: int, dest: int) -> tuple[list[int], int]:
    seg = order[i:i + length]
    rest = order[:i] + order[i + length:]
    dest = max(0, min(len(rest), dest))
    return rest[:dest] + seg + rest[dest:], min(i, dest)


def _op_tardy_pull(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    _b, k = _pick_weighted_tardy(parent, rng)
    new_k = rng.randint(0, max(0, int(k * 0.65)))
    blk = order.pop(k)
    order.insert(new_k, blk)
    return order, min(k, new_k), True, "tardy_pull"


def _op_blocker_precede(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    b, k = _pick_weighted_tardy(parent, rng)
    bay = parent.bay_of[b]
    blockers = []
    for x in order[:k]:
        if parent.bay_of[x] != bay:
            continue
        if parent.exit_of[x] >= parent.entry_of[b]:
            blockers.append((parent.exit_of[x], x))
    if not blockers:
        return _op_tardy_pull(parent, dec, rng)
    blockers.sort(reverse=True)
    target = blockers[min(len(blockers) - 1, rng.randrange(min(3, len(blockers))))][1]
    j = order.index(target)
    blk = order.pop(k)
    order.insert(j, blk)
    return order, min(j, k), True, "blocker_precede"


def _op_segment_relocate(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    n = len(order)
    if parent.tardy_positions:
        center = rng.choice(parent.tardy_positions)
        length = rng.randint(3, min(10, n))
        i = max(0, min(n - length, center - rng.randint(0, length - 1)))
        dest = max(0, i - rng.randint(4, max(8, n // 5)))
    else:
        length = rng.randint(3, min(10, n))
        i = rng.randrange(n - length + 1)
        dest = max(0, min(n - length, i + rng.randint(-n // 5, n // 5)))
    out, first = _segment_relocate(order, i, length, dest)
    return out, first, True, "segment_relocate"


def _op_reverse_window(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    n = len(order)
    anchor = rng.choice(parent.tardy_positions) if parent.tardy_positions else rng.randrange(n)
    i = max(0, anchor - rng.randint(2, min(10, anchor + 1)))
    j = min(n - 1, anchor + rng.randint(2, min(12, n - anchor)))
    order[i:j + 1] = reversed(order[i:j + 1])
    return order, i, True, "reverse_window"


def _related_block_set(parent: Individual, dec: OrderDecoder, rng: random.Random) -> list[int]:
    n = len(parent.order)
    blocks = dec.blocks
    anchor_b, anchor_pos = _pick_weighted_tardy(parent, rng)
    anchor = blocks[anchor_b]
    rel = []
    for b in parent.order:
        bb = blocks[b]
        score = 0
        if parent.bay_of[b] == parent.bay_of[anchor_b]:
            score += 3
        if abs(bb["due_date"] - anchor["due_date"]) <= 18:
            score += 2
        if abs(bb["release_time"] - anchor["release_time"]) <= 18:
            score += 1
        if len(dec.fits[b]) <= 3:
            score += 1
        if score > 0:
            rel.append((score, abs(parent.order.index(b) - anchor_pos), b))
    rel.sort(key=lambda x: (-x[0], x[1], x[2]))
    take = rng.randint(5, min(20, max(5, len(rel))))
    chosen = [b for _s, _d, b in rel[:take]]
    if anchor_b not in chosen:
        chosen[0] = anchor_b
    return chosen


def _op_destroy_reinsert(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    chosen = set(_related_block_set(parent, dec, rng))
    kept = [b for b in order if b not in chosen]
    removed = [b for b in order if b in chosen]
    blocks = dec.blocks
    mode = rng.choice(("due", "release", "scarcity", "mixed", "random"))
    if mode == "due":
        removed.sort(key=lambda b: (blocks[b]["due_date"], blocks[b]["release_time"], b))
    elif mode == "release":
        removed.sort(key=lambda b: (blocks[b]["release_time"], blocks[b]["due_date"], b))
    elif mode == "scarcity":
        removed.sort(key=lambda b: (len(dec.fits[b]), blocks[b]["due_date"], b))
    elif mode == "mixed":
        removed.sort(key=lambda b: (len(dec.fits[b]), blocks[b]["release_time"],
                                    blocks[b]["due_date"], -blocks[b]["workload"], b))
    else:
        rng.shuffle(removed)
    insert_at = min(parent.order.index(b) for b in chosen)
    out = kept[:insert_at] + removed + kept[insert_at:]
    return out, insert_at, False, "destroy_reinsert"


def _op_overlap_shuffle(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    blocks = dec.blocks
    b, _k = _pick_weighted_tardy(parent, rng)
    bd = blocks[b]
    positions = []
    for idx, x in enumerate(order):
        xd = blocks[x]
        if (max(xd["release_time"], bd["release_time"])
                <= min(xd["due_date"], bd["due_date"]) + 8):
            positions.append(idx)
    if len(positions) < 4:
        return _op_reverse_window(parent, dec, rng)
    lo, hi = min(positions), max(positions)
    window = order[lo:hi + 1]
    rng.shuffle(window)
    window.sort(key=lambda x: (
        len(dec.fits[x]),
        blocks[x]["due_date"] - 0.35 * blocks[x]["release_time"],
        -blocks[x]["workload"], rng.random()))
    order[lo:hi + 1] = window
    return order, lo, False, "overlap_shuffle"


def _op_scarcity_pull(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    scarce = sorted(range(len(order)),
                    key=lambda k: (len(dec.fits[order[k]]), -k))[: max(8, len(order) // 10)]
    k = rng.choice(scarce)
    new_k = rng.randint(0, max(0, int(k * 0.5)))
    blk = order.pop(k)
    order.insert(new_k, blk)
    return order, min(k, new_k), True, "scarcity_pull"


def _op_component_swap(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    n = len(order)
    blocks = dec.blocks
    centers = parent.tardy_positions if len(parent.tardy_positions) >= 2 else list(range(n))
    for _ in range(20):
        c1, c2 = sorted(rng.sample(centers, 2))
        len1 = rng.randint(3, min(10, n - c1))
        min_c2 = c1 + len1
        if min_c2 >= n - 2:
            continue
        c2 = max(c2, min_c2)
        if c2 >= n - 2:
            continue
        len2 = rng.randint(3, min(10, n - c2))
        if c1 + len1 <= c2:
            break
    else:
        return _op_segment_relocate(parent, dec, rng)
    a = order[c1:c1 + len1]
    b = order[c2:c2 + len2]
    middle = order[c1 + len1:c2]
    merged = order[:c1] + b + middle + a + order[c2 + len2:]
    first = c1
    if rng.random() < 0.5:
        window = merged[first:first + len(a) + len(b)]
        window.sort(key=lambda x: (blocks[x]["due_date"], len(dec.fits[x]), -blocks[x]["workload"], x))
        merged[first:first + len(window)] = window
    return merged, first, False, "component_swap"


def _op_large_restart(parent: Individual, dec: OrderDecoder, rng: random.Random):
    order = list(parent.order)
    n = len(order)
    frac = rng.uniform(0.15, 0.40)
    take = max(6, int(n * frac))
    idxs = sorted(rng.sample(range(n), take))
    chunk = [order[i] for i in idxs]
    blocks = dec.blocks
    chunk.sort(key=lambda b: (
        len(dec.fits[b]) + rng.random(),
        blocks[b]["due_date"] - 0.25 * blocks[b]["release_time"] + 3.0 * rng.random(),
        -blocks[b]["workload"]))
    if rng.random() < 0.5:
        rng.shuffle(chunk)
    for i, b in zip(idxs, chunk):
        order[i] = b
    return order, idxs[0], False, "large_restart"


OPERATORS = (
    _op_tardy_pull,
    _op_blocker_precede,
    _op_segment_relocate,
    _op_reverse_window,
    _op_destroy_reinsert,
    _op_overlap_shuffle,
    _op_scarcity_pull,
    _op_component_swap,
    _op_large_restart,
)


def _accept(pop: list[Individual], child: Individual) -> bool:
    same = [i for i, ind in enumerate(pop) if ind.signature == child.signature]
    if same:
        idx = same[0]
        if child.cost < pop[idx].cost - 1e-6:
            pop[idx] = child
            return True
        return False
    worst_i = max(range(len(pop)), key=lambda i: (pop[i].cost, pop[i].source))
    if len(pop) < POP_SIZE:
        pop.append(child)
        return True
    if child.cost < pop[worst_i].cost - 1e-6:
        pop[worst_i] = child
        return True
    return False


def _choose_operator(stats: dict[str, OperatorStat], rng: random.Random):
    names = [op.__name__[4:] for op in OPERATORS]
    weights = [stats[name].score() for name in names]
    pick = rng.choices(names, weights=weights, k=1)[0]
    for op in OPERATORS:
        if op.__name__[4:] == pick:
            return op
    return OPERATORS[0]


def _decode_candidate(dec: OrderDecoder, parent: Individual, order, first_change: int,
                      use_env: bool, label: str):
    if len(order) != dec.n or len(set(order)) != dec.n:
        return None
    st, ck, internal, _placed, env = dec.decode(
        order,
        base_ckpts=parent.ckpts,
        resume_at=first_change,
        envelope=parent.env if use_env else None,
        env_slack=0.15 if use_env else 0.0,
        record_envelope=True,
    )
    if internal == float("inf"):
        return None
    if internal >= parent.internal - 1e-6 and use_env:
        return None
    return _make_individual(dec, order, st, ck, internal, env, label, validate=False)


def search(name: str, budget_s: float, seed: int):
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    rng = random.Random(seed)
    deadline = time.monotonic() + budget_s
    checkpoints = [ck for ck in CHECKPOINTS if ck < budget_s]

    pop: list[Individual] = []
    best = None
    best_full = None
    first_feasible_t = None
    seed_records = []
    for tag, order in _seed_orders(dec, rng):
        st, ck, internal, _p, env = dec.decode(order, record_envelope=True)
        if internal == float("inf"):
            continue
        ind = _make_individual(dec, order, st, ck, internal, env, tag, validate=True)
        pop.append(ind)
        seed_records.append((tag, ind.cost))
        if best is None or ind.cost < best.cost:
            best = ind
            best_full = ind
    if not pop:
        raise RuntimeError("no feasible seeds")
    pop.sort(key=lambda x: x.cost)
    pop = pop[:POP_SIZE]
    best = min(pop, key=lambda x: x.cost)
    best_full = min((x for x in pop if x.validated), key=lambda x: x.cost)
    first_feasible_t = 0.0
    validations = len(pop)

    op_stats = {op.__name__[4:]: OperatorStat() for op in OPERATORS}
    evals = accepts = 0
    curves = []
    next_ck_i = 0
    last_log = time.monotonic()
    while time.monotonic() < deadline:
        now = time.monotonic()
        elapsed = now - (deadline - budget_s)
        while next_ck_i < len(checkpoints) and elapsed >= checkpoints[next_ck_i]:
            curves.append({"t": checkpoints[next_ck_i], "best": best.cost, "evals": evals})
            next_ck_i += 1

        parent = min(rng.sample(pop, min(4, len(pop))), key=lambda x: x.cost)
        op = _choose_operator(op_stats, rng)
        t0 = time.monotonic()
        child_order, first_change, use_env, opname = op(parent, dec, rng)
        child = _decode_candidate(dec, parent, child_order, first_change, use_env, opname)
        spent = time.monotonic() - t0
        stat = op_stats[opname]
        stat.attempts += 1
        stat.spent += spent
        evals += 1
        if child is not None and child.cost < parent.cost - 1e-6 and _accept(pop, child):
            accepts += 1
            gain = parent.cost - child.cost
            stat.accepts += 1
            stat.gain += gain
            if child.cost < best.cost - 1e-6:
                _sol, frc = dec.check(dec.decode(child.order)[0])
                validations += 1
                if frc["feasible"] and abs(frc["objective"] - child.cost) <= 1e-6:
                    child.validated = True
                    best = child
                    if child.cost < best_full.cost - 1e-6:
                        best_full = child
            elif accepts % 10 == 0:
                _sol, frc = dec.check(dec.decode(child.order)[0])
                validations += 1
                if not frc["feasible"] or abs(frc["objective"] - child.cost) > 1e-6:
                    raise RuntimeError(f"periodic full-check failed for {opname}")
        if time.monotonic() - last_log > 20:
            cm = dec.cache_metrics()
            print(
                f"{name} t={elapsed:5.1f}s evals={evals} acc={accepts} "
                f"best={best.cost:,.0f} eps={evals/max(1e-6, elapsed):.2f} "
                f"cache_hit={(cm['parent_resume_hits'] + cm['global_resume_hits']) / max(1, cm['decode_calls']):.2%} "
                f"reuse={cm['resume_fraction_avg']:.2%}",
                flush=True,
            )
            last_log = time.monotonic()

    total_elapsed = budget_s - max(0.0, deadline - time.monotonic())
    while next_ck_i < len(checkpoints):
        curves.append({"t": checkpoints[next_ck_i], "best": best.cost, "evals": evals})
        next_ck_i += 1
    metrics = dec.cache_metrics()
    results = {
        "instance": name,
        "seed": seed,
        "budget_s": budget_s,
        "best_cost": best.cost,
        "best_validated_cost": best_full.cost,
        "best_source": best.source,
        "evals": evals,
        "accepts": accepts,
        "validations": validations,
        "evals_per_sec": evals / max(1e-6, total_elapsed),
        "first_feasible_s": first_feasible_t,
        "cache": metrics,
        "seed_costs": seed_records,
        "checkpoints": curves,
        "operators": {
            k: {
                "attempts": v.attempts,
                "accepts": v.accepts,
                "gain": v.gain,
                "spent": v.spent,
                "gain_per_s": v.gain / max(1e-6, v.spent),
            }
            for k, v in op_stats.items()
        },
    }
    print(
        f"FINAL {name}: best={best.cost:,.0f} seed={best.source} "
        f"evals={evals} acc={accepts} eps={results['evals_per_sec']:.2f} "
        f"cache_global={metrics['global_resume_hits']} "
        f"reuse={metrics['resume_fraction_avg']:.2%}",
        flush=True,
    )
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"search_{name}_s{seed}.json")
    with open(out, "w") as fh:
        json.dump(results, fh, indent=2)
    return best, results


if __name__ == "__main__":
    nm = sys.argv[1] if len(sys.argv) > 1 else "prob_38"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    sd = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    search(nm, budget, sd)
