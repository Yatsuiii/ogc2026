"""Simulated-annealing reinsertion pass: escapes local optima the core engine's
strict-improvement-only hill climbing structurally cannot reach.

Motivation: an exact CP-SAT proof (research/... cross-bay kill-gate) showed the
core engine's converged solution on the dense/gated instance class is already
optimal over 24-block joint windows -- no single-window rearrangement can
improve it. But EVERY move-generating pass in _v95_core.py (reinsertion sweep,
make-room, resequence, eject-chain, rebalance, preference-relocate, and the
Phase-4 restart/shake diversification) accepts a candidate ONLY on strict
objective improvement, never temporarily worse. So the entire search, however
rich its move set, can only ever walk monotonically downhill -- it can never
traverse a path that requires stepping through a worse intermediate state to
reach a better one, even using the EXACT SAME single-block-reinsertion move the
engine already tries. That is the textbook situation simulated annealing exists
for, and it has never been tried anywhere in this project.

This module reuses the validated single-block placement primitive
(_v95_core._try_place_block, the SAME move _reinsertion_sweep uses) and the
incremental feasibility checker (_incr_feasible_insert), never modifying
_v95_core.py. It runs on an ALREADY-CONVERGED incumbent (never from-empty --
sidesteps the whole failure mode that killed every from-scratch construction
attempt on this class: rolling-horizon CP-SAT, order-only CP-SAT, EDD-fix,
backward-reservation). Only the ACCEPTANCE rule differs from the engine's own
sweep: temporarily-worse moves are accepted with probability exp(-delta/T), T
cooling geometrically over the run; the best TRUE-objective state seen is
tracked via the engine's own _BestSeen (same reasoning as the engine itself:
the approx objective it's steered by can diverge from the true checker score,
so the last state can be worse than an earlier one).
"""
from __future__ import annotations

import math
import random
import time

import _v95_core as M
from utils import Bay, check_feasibility


def _pick_block(assignments, blocks_data, tardy_bias, rng):
    """Weighted move-target selection: `tardy_bias` of the time pick from
    currently-tardy blocks (concentrates search where the objective actually
    lives), else uniform random (keeps the chain able to reach anywhere,
    including blocks that only look "fine" because of what's around them)."""
    if rng.random() < tardy_bias:
        tardy = [bid for bid, a in assignments.items()
                if a["exit"] > blocks_data[bid]["due_date"]]
        if tardy:
            return rng.choice(tardy)
    return rng.choice(list(assignments.keys()))


def _sa_step(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, cur_obj,
            tardy_bias, rng):
    """One remove/reinsert/accept-or-revert step. Returns the (possibly
    unchanged) cur_obj."""
    bid = _pick_block(assignments, blocks_data, tardy_bias, rng)
    old = M._remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
    new = M._try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                             bay_loads, bay_weights, w1, w2, w3)
    if new is None or not M._incr_feasible_insert(prob_info, bays, assignments, bid, new):
        M._insert_block(old, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)
        return cur_obj, None
    M._insert_block(new, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)
    new_obj = M._compute_objective_approx(prob_info, assignments, bay_loads, bay_weights)
    return new_obj, old if new_obj > cur_obj else None


def _calibrate_t0(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                  assignments, bay_placed, bay_schedule, bay_loads, cur_obj,
                  tardy_bias, rng, n_samples=80, target_accept=0.5):
    """Empirically sample worse-move deltas from THIS incumbent and set T0 so a
    median-sized worse move is accepted with probability `target_accept`.
    Delta scale varies hugely by instance (objective magnitude, congestion) and
    even by how converged the incumbent already is, so a fixed fraction of the
    objective is not a reliable temperature -- an untuned guess (0.2% of obj)
    measured a 17x-too-cold temperature on a first pass (median delta ~520k vs
    guessed T0 ~31k, so exp(-delta/T) was ~0 and the run degenerated into plain
    hill climbing, see ogc2026 SA memory)."""
    deltas = []
    for _ in range(n_samples):
        new_obj, reverted_old = _sa_step(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, cur_obj,
            tardy_bias, rng)
        if reverted_old is None:
            cur_obj = new_obj
            continue
        deltas.append(new_obj - cur_obj)
        bid = reverted_old["block_id"]
        M._remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
        M._insert_block(reverted_old, bay_placed, bay_schedule, bay_loads,
                        blocks_data, assignments)
    if not deltas:
        return max(1.0, cur_obj * 0.002), cur_obj
    deltas.sort()
    median = deltas[len(deltas) // 2]
    return max(1.0, median / -math.log(target_accept)), cur_obj


def anneal(prob_info: dict, sol: dict, deadline: float, tardy_bias: float = 0.7,
          reheat_frac: float = 0.25, seed: int = 1):
    """Simulated-annealing reinsertion starting from an already-converged `sol`.
    Runs until `deadline`; returns ({"operations": ...}, true_objective) for the
    best TRUE-objective state seen. `reheat_frac`: the temperature schedule
    resets to its starting value this fraction of the way through the budget,
    repeatedly -- a single monotonic cooldown risks freezing into pure hill
    climbing well before the budget is spent; periodic reheats give the chain
    multiple independent chances to find a different escape."""
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    bay_weights = M._bay_weights(prob_info["bays"])
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]

    rc0 = check_feasibility(prob_info, sol)
    assignments, bay_placed, bay_schedule, bay_loads = M._parse_solution(prob_info, sol)
    cur_obj = M._compute_objective_approx(prob_info, assignments, bay_loads, bay_weights)
    tracker = M._BestSeen(prob_info, assignments, rc0["objective"])

    rng = random.Random(seed)
    t_start = time.monotonic()
    budget = deadline - t_start
    t0, cur_obj = _calibrate_t0(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                                assignments, bay_placed, bay_schedule, bay_loads,
                                cur_obj, tardy_bias, rng)
    print(f"[SA] calibrated t0={t0:,.0f}", flush=True)
    period = max(1.0, budget * reheat_frac)
    evals = accepts_worse = 0

    while time.monotonic() < deadline:
        elapsed_in_period = (time.monotonic() - t_start) % period
        frac = elapsed_in_period / period
        T = t0 * (0.02 ** frac)  # geometric cooldown to 2% of t0 each period

        new_obj, reverted_old = _sa_step(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, cur_obj,
            tardy_bias, rng)
        evals += 1
        if reverted_old is None:
            cur_obj = new_obj
            continue
        delta = new_obj - cur_obj
        if rng.random() < math.exp(-delta / T):
            cur_obj = new_obj
            accepts_worse += 1
            if new_obj < tracker.true_obj:
                tracker.offer(assignments)
        else:
            bid = reverted_old["block_id"]
            M._remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
            M._insert_block(reverted_old, bay_placed, bay_schedule, bay_loads,
                            blocks_data, assignments)

    tracker.offer(assignments)
    print(f"[SA] evals={evals} accepted_worse={accepts_worse} "
          f"best_true_obj={tracker.true_obj:,.0f}", flush=True)
    return {"operations": M._build_operations(tracker.assign, tracker.order_keys)}, tracker.true_obj
