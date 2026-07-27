"""Fixed-budget decoder curves vs v107's canonical full-40 results.

One 150s ordering search per instance with anytime snapshots at
30/60/90/120/150s (raw curve from a single incremental run), then an identical
settle treatment (polish -> eject/xbay/deep-room settle -> CP re-time, 70s) for
every snapshot: the settled curve. Also records the search-progress trace
(best internal cost every 5s) for the prefix-predictiveness analysis.

Usage: PYTHONHASHSEED=0 python3 curves.py prob_31 [seed=1]
Writes curves_<inst>.json
"""

from __future__ import annotations

import json
import os
import random
import sys
import time

from decoder import MODS, OrderDecoder, load_instance
from search import Individual, _accept, _mutate, _seed_orders, _tardy_positions

sys.path.insert(0, MODS)

import _access_graph as access  # noqa: E402
import cp_retime  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import check_feasibility  # noqa: E402

V107 = {"prob_26": 12_949_578, "prob_31": 11_020_292, "prob_33": 12_993_318,
        "prob_35": 3_969_598, "prob_38": 55_028_617, "prob_39": 19_749_907,
        "prob_40": 3_002_282, "prob_27": 33_981_925}

CHECKPOINTS = (30.0, 60.0, 90.0, 120.0, 150.0)
SETTLE_S = 70.0


def settle_snapshot(prob, sol, budget: float):
    """The v107 tail treatment: polish -> settle -> retime, checker-gated."""
    deadline = time.monotonic() + budget
    access._reset_order_state()
    sol, rc = access._polish(prob, sol, min(deadline - 45.0,
                                            time.monotonic() + 15.0))
    sol, rc = access.settle(prob, sol, deadline - 10.0)
    if rc["obj1"] > 0 and time.monotonic() < deadline - 5.0:
        try:
            assignments, _, _, _ = M._parse_solution(prob, sol)
            n = cp_retime.retime(prob, assignments, deadline - 0.5,
                                 per_bay_t=M._CP_RETIME_T)
            if n > 0:
                cand = {"operations": M._build_operations(assignments)}
                crc = check_feasibility(prob, cand)
                if crc["feasible"] and crc["objective"] < rc["objective"]:
                    sol, rc = cand, crc
        except Exception as exc:  # noqa: BLE001
            print(f"  retime failed: {exc}", flush=True)
    return sol, rc


def run_curve(name: str, seed: int) -> dict:
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    rng = random.Random(seed)
    n = dec.n

    pop: list[Individual] = []
    t0 = time.monotonic()
    for order in _seed_orders(dec, rng):
        st, ck, cost, _p, env = dec.decode(order, record_envelope=True)
        if cost < float("inf"):
            pop.append(Individual(order, cost, ck, env,
                                  _tardy_positions(dec, order, st)))
    pop.sort(key=lambda x: x.cost)
    best = pop[0]
    snapshots: dict[float, list] = {}
    trace: list[tuple[float, float]] = [(time.monotonic() - t0, best.cost)]
    evals = 0
    next_trace = 5.0
    ck_iter = iter(CHECKPOINTS)
    next_ck = next(ck_iter)

    while True:
        t = time.monotonic() - t0
        if t >= next_ck:
            snapshots[next_ck] = list(best.order)
            try:
                next_ck = next(ck_iter)
            except StopIteration:
                break
        if t >= next_trace:
            trace.append((round(t, 1), best.cost))
            next_trace += 5.0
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

    rec = {"name": name, "seed": seed, "n": n, "evals_150s": evals,
           "v107": V107.get(name), "trace": trace, "cells": {}}
    for ck_t, order in sorted(snapshots.items()):
        _eval_snapshot(rec, prob, dec, name, ck_t, order)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       f"curves_{name}.json")
    with open(out, "w") as fh:
        json.dump(rec, fh, indent=1)
    print(f"wrote {out}", flush=True)
    return rec


def _eval_snapshot(rec: dict, prob: dict, dec: OrderDecoder, name: str,
                   ck_t: float, order: list) -> None:
    """Raw + settled objective for one snapshot; keeps the best settled
    solution on disk for later batch-mate validation."""
    st, _, _cost, _p, _e = dec.decode(order)
    sol, rc = dec.check(st)
    raw = rc["objective"] if rc["feasible"] else None
    s_sol, s_rc = settle_snapshot(prob, sol, SETTLE_S)
    settled = s_rc["objective"] if s_rc["feasible"] else None
    v = V107.get(name)
    cell = {"raw": raw, "settled": settled,
            "raw_vs_v107": round((raw / v - 1) * 100, 2) if raw and v else None,
            "settled_vs_v107": (round((settled / v - 1) * 100, 2)
                                if settled and v else None)}
    rec["cells"][str(int(ck_t))] = cell
    print(f"{name} @{ck_t:.0f}s raw={raw:,.0f} settled={settled:,.0f} "
          f"({cell['settled_vs_v107']:+.2f}% vs v107)", flush=True)
    if settled and (rec.get("best_settled") is None
                    or settled < rec["best_settled"]):
        rec["best_settled"] = settled
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               f"best_settled_{name}.json"), "w") as fh:
            json.dump(s_sol, fh, separators=(",", ":"))


if __name__ == "__main__":
    nm = sys.argv[1] if len(sys.argv) > 1 else "prob_31"
    sd = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    run_curve(nm, sd)
