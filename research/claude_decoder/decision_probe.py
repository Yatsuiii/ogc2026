"""Single-decision sensitivity probe for the fast order decoder.

This is deliberately smaller than a placement beam.  It starts from the best
order found by the existing order search, then forces one non-greedy feasible
bay/orientation decision and greedily re-decodes the suffix.  A material win
would establish that the decoder's order-only representation is leaving a
reachable constructive basin on the table; no win means not to build a beam.

Usage: python3 decision_probe.py prob_40 [search_s=45] [max_trials=20]
"""

from __future__ import annotations

import math
import random
import sys
import time

from decoder import M, OrderDecoder, _fast_incr_feasible_insert, load_instance
from search import _mutate, _seed_orders, _tardy_positions, Individual


class ForcedDecoder(OrderDecoder):
    """Order decoder with one exact, pre-selected placement override."""

    def __init__(self, prob: dict, forced_bid: int, forced_assign: dict):
        super().__init__(prob)
        self.forced_bid = forced_bid
        self.forced_assign = dict(forced_assign)
        self.used = False

    def _place_one(self, st, bid):
        if bid == self.forced_bid and not self.used:
            a = self.forced_assign
            if _fast_incr_feasible_insert(self.prob, self.bays,
                                          st.placed[a["bay_id"]],
                                          st.schedules[a["bay_id"]], bid, a):
                self.used = True
                return a
            return None
        return super()._place_one(st, bid)


def _options(dec: OrderDecoder, st, bid: int) -> list[tuple[float, dict]]:
    """Best exact placement from every feasible bay/orientation combination."""
    bd = dec.blocks[bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    workload, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    found: list[tuple[float, dict]] = []
    for j, oi, bb in dec.fits[bid]:
        bay = dec.bays[j]
        active = [blk for blk, (_e, exit_t) in zip(st.placed[j], st.schedules[j])
                  if exit_t > rel]
        aabbs = [block.bounding_rect() for block in active]
        positions = M._gen_candidates(bay, active, aabbs, bb)
        while positions:
            _score, assign = M._scan_candidates(
                positions, bid, bd, j, oi, bb, bay, st.placed[j], st.schedules[j],
                rel, proc, due, workload, smax - prefs[j], st.loads,
                dec.bay_weights, dec.w1, dec.w2, dec.w3, float("inf"), None)
            if assign is None:
                break
            if _fast_incr_feasible_insert(dec.prob, dec.bays, st.placed[j],
                                          st.schedules[j], bid, assign):
                loads = list(st.loads)
                loads[j] += workload
                score = (dec.w1 * max(0, assign["exit"] - due)
                         + dec.w2 * dec._z2(loads)
                         + dec.w3 * (smax - prefs[j]))
                found.append((score, assign))
                break
            rejected = (assign["x"], assign["y"])
            positions = [p for p in positions if p != rejected]
    return sorted(found, key=lambda item: item[0])


def _best_order(prob: dict, budget: float) -> tuple[list[int], float]:
    dec = OrderDecoder(prob)
    rng = random.Random(1)
    pop: list[Individual] = []
    for order in _seed_orders(dec, rng):
        st, ck, cost, _placed, env = dec.decode(order, record_envelope=True)
        if math.isfinite(cost):
            pop.append(Individual(order, cost, ck, env,
                                  _tardy_positions(dec, order, st)))
    pop.sort(key=lambda x: x.cost)
    best = pop[0]
    deadline = time.monotonic() + budget
    while time.monotonic() < deadline:
        parent = pop[rng.randrange(len(pop))]
        child_order, first = _mutate(parent, dec.n, rng)
        st, ck, cost, _placed, env = dec.decode(
            child_order, base_ckpts=parent.ckpts, resume_at=first,
            envelope=parent.env, env_slack=0.05, record_envelope=True)
        if not math.isfinite(cost) or cost >= parent.cost - 1e-6:
            continue
        child = Individual(child_order, cost, ck, env,
                           _tardy_positions(dec, child_order, st))
        worst = max(range(len(pop)), key=lambda i: pop[i].cost)
        pop[worst] = child
        if cost < best.cost:
            best = child
    return list(best.order), best.cost


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_40"
    search_s = float(sys.argv[2]) if len(sys.argv) > 2 else 45.0
    max_trials = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    prob = load_instance(name)
    order, internal = _best_order(prob, search_s)
    base = OrderDecoder(prob)
    state, _ck, _cost, placed, _env = base.decode(order)
    sol, rc = base.check(state)
    print(f"BASE {name} search={search_s:.0f}s placed={placed}/{base.n} "
          f"internal={internal:,.0f} checker={rc['objective']:,.0f}", flush=True)

    # Start with blocks that are already late, then earlier positions; this maximizes
    # the chance that an alternative bay changes the high-weight Z1 basin.
    tardy = _tardy_positions(base, order, state)
    positions = list(dict.fromkeys(tardy + list(range(min(base.n, 40)))))
    trials: list[tuple[int, dict, float]] = []
    prefix = OrderDecoder(prob)
    st = type(state)(prefix.nb)
    for k, bid in enumerate(order):
        if k in positions:
            opts = _options(prefix, st, bid)
            for score, assign in opts[1:3]:
                trials.append((bid, assign, score))
        assigned = prefix._place_one(st, bid) or prefix._fallback(st, bid)
        if assigned is None:
            break
        block = prefix.blocks[bid]
        st.primary += (prefix.w1 * max(0, assigned["exit"] - block["due_date"])
                       + prefix.w3 * (max(block["bay_preferences"])
                                      - block["bay_preferences"][assigned["bay_id"]]))
        M._insert_block(assigned, st.placed, st.schedules, st.loads,
                        prefix.blocks, st.assignments)

    trials.sort(key=lambda item: item[2])
    for idx, (bid, assignment, score) in enumerate(trials[:max_trials], 1):
        trial = ForcedDecoder(prob, bid, assignment)
        tst, _ck, cost, count, _env = trial.decode(order)
        if count != trial.n or not trial.used:
            print(f"TRIAL {idx:02d} block={bid} skipped", flush=True)
            continue
        _tsol, trc = trial.check(tst)
        delta = trc["objective"] - rc["objective"]
        print(f"TRIAL {idx:02d} block={bid} bay={assignment['bay_id']} "
              f"entry={assignment['entry']} delta={delta:+,.0f} "
              f"obj={trc['objective']:,.0f} feasible={trc['feasible']}", flush=True)


if __name__ == "__main__":
    main()
