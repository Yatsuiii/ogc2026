"""Cheap two-stage regret frontier for the from-empty preference-regret beam
constructor (see `pref_regret_beam.py` for the original design and the exact-regret
/ plain-EDD baselines this compares against).

Motivation (from the first diagnostic, `REPORT.md`): the exact-regret frontier costs
6-12x more per beam step than strict-EDD block choice (it fully enumerates
candidates -- geometry, slot search, incremental feasibility -- for every pool
candidate just to RANK them), so at matched wall-clock budget its beam is starved
down to width 4-8 while EDD gets 60-200. That is not a fair test of whether
regret-based ordering helps; it is a test of whether a narrow beam beats a wide one
(it doesn't). This module fixes the cost asymmetry instead of the ordering.

Two-stage frontier
-------------------
Stage 1 (cheap, O(n_bays) per remaining block, no geometry): rank every remaining
block by an APPROXIMATE regret computed only from:
  - preferred-bay deficit (bay_preferences, static),
  - release/due slack (static),
  - static geometry scarcity (bbox-vs-bay-dimensions fit count, precomputed ONCE per
    instance -- it never depends on occupancy, so it is not re-derived per step),
  - current per-bay load (state.loads) and a "busy-until" exit-time envelope
    (state.busy_until: the latest exit time committed to each bay so far) used to
    approximate the next feasible entry/exit and hence approximate tardiness,
    without any candidate-position enumeration or slot search.
This ranks the FULL remaining set cheaply; only the top `shortlist_k` (3-5) go to
stage 2.

Stage 2 (expensive, exact): run the real `_block_options` (candidate geometry +
earliest-slot search + incremental feasibility) for just the shortlisted blocks.
From those exact results, pick the best 2 block choices by EXACT regret (2nd-best
distinct-bay option minus best), then branch each on its best 2 distinct
(bay, orientation) placements -- up to 4 children per parent state, same
place-branch semantics as the exact-regret path in pref_regret_beam.py.

Diversity buckets
------------------
Beam selection is no longer pure top-K-by-cost. Children are bucketed by a coarse
signature of (per-bay load fraction, cumulative preference deficit decile); at most
`max_per_bucket` survive per bucket before the remaining beam slots are filled by
best-cost overflow. This stops one attractor trajectory (and its near-clones) from
occupying the entire beam, which is what the first diagnostic found was happening
under pure cost-sort at wide beam (a hard plateau from beam=60 to beam=200).

Kept entirely from-empty; the authoritative checker (`utils.check_feasibility`) is
used only to score COMPLETE states, exactly as in pref_regret_beam.py.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay  # noqa: E402

from pref_regret_beam import (  # noqa: E402
    BeamState, _apply, _block_options, _resolve_stuck, _z2, score_complete,
)


# ---------------------------------------------------------------------------
# Static (occupancy-independent) geometry scarcity, computed once per instance
# ---------------------------------------------------------------------------

def _static_geo_scarcity(prob, bays):
    """bid -> 1 / (# (bay, orientation) combos whose bbox fits the bay's raw
    dimensions). Pure instance geometry: never touches placement state, so it is
    computed once and reused for every step of every beam state."""
    out = {}
    for bid, bd in enumerate(prob["blocks"]):
        fit = 0
        for bay in bays:
            for oi in range(len(bd["shape"])):
                bb = bg._block_bbox(bd, oi)
                if (math.ceil(-bb[0]) <= math.floor(bay.width - bb[2])
                        and math.ceil(-bb[1]) <= math.floor(bay.height - bb[3])):
                    fit += 1
        out[bid] = 1.0 / max(1, fit)
    return out


# ---------------------------------------------------------------------------
# Stage 1: cheap approximate ranking of ALL remaining blocks
# ---------------------------------------------------------------------------

def _approx_bay_cost(state: BeamState, bd, j, bay_weights, w1, w2, w3):
    """Approximate marginal cost of dropping `bd` into bay j RIGHT NOW, using only
    the running busy-until envelope and current loads -- no candidate positions, no
    slot search. This is a lower-bound-ish estimate (assumes the block can enter the
    instant the bay's last committed exit happens), used purely for cheap ranking,
    never for the kept solution."""
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    entry = max(rel, state.busy_until[j])
    exit_t = entry + proc
    tardy = max(0, exit_t - due)
    smax = max(bd["bay_preferences"])
    pref = smax - bd["bay_preferences"][j]
    new_loads = list(state.loads)
    new_loads[j] += bd["workload"]
    z2 = _z2(new_loads, bay_weights)
    return w1 * tardy + w2 * z2 + w3 * pref


def _approx_priority(state: BeamState, prob, bid, bay_weights, w1, w2, w3,
                     geo_scarcity, weights, n_bays):
    reg_w, slack_w, scar_w, geo_w = weights
    bd = prob["blocks"][bid]
    costs = sorted(_approx_bay_cost(state, bd, j, bay_weights, w1, w2, w3)
                    for j in range(n_bays))
    best = costs[0]
    second = costs[1] if len(costs) > 1 else best
    regret = second - best
    smax = max(bd["bay_preferences"])
    pref_ok_bays = sum(1 for j in range(n_bays)
                        if smax - bd["bay_preferences"][j] == 0)
    scarcity = 1.0 / max(1, pref_ok_bays)
    slack = bd["due_date"] - bd["release_time"] - bd["processing_time"]
    geo = geo_scarcity.get(bid, 1.0)
    return (reg_w * regret + scar_w * scarcity * 1000.0
            + geo_w * geo * 1000.0 - slack_w * slack)


def _shortlist(state: BeamState, prob, bay_weights, w1, w2, w3, geo_scarcity,
               weights, n_bays, shortlist_k):
    scored = [
        (_approx_priority(state, prob, bid, bay_weights, w1, w2, w3,
                          geo_scarcity, weights, n_bays), bid)
        for bid in state.remaining
    ]
    scored.sort(key=lambda t: -t[0])
    return [bid for _pri, bid in scored[:shortlist_k]]


# ---------------------------------------------------------------------------
# Stage 2: exact enumeration for the shortlist only, pick top-2 blocks by exact
# regret, branch each on its top-2 distinct (bay, orientation) placements.
# ---------------------------------------------------------------------------

def _exact_regret(opts):
    if not opts:
        return None
    best = opts[0][0]
    second = None
    for c, a in opts[1:]:
        if a["bay_id"] != opts[0][1]["bay_id"]:
            second = c
            break
    return (second - best) if second is not None else 0.0


def _top_distinct(opts, k):
    out, used = [], set()
    for cost, a in opts:
        key = (a["bay_id"], a["orient_idx"])
        if key in used:
            continue
        used.add(key)
        out.append((cost, a))
        if len(out) >= k:
            break
    return out


def _diversity_bucket(state: BeamState, load_bin, pref_bin, n_bays):
    load_sig = tuple(int(state.loads[j] // load_bin) for j in range(n_bays))
    pref_sig = int(state.pref_deficit_sum // pref_bin)
    return (load_sig, pref_sig)


def _select_beam(children, beam_width, load_bin, pref_bin, n_bays,
                 max_per_bucket=2):
    children.sort(key=lambda s: s.cost)
    selected, overflow, counts = [], [], {}
    for s in children:
        key = _diversity_bucket(s, load_bin, pref_bin, n_bays)
        c = counts.get(key, 0)
        if c < max_per_bucket:
            counts[key] = c + 1
            selected.append(s)
        else:
            overflow.append(s)
        if len(selected) >= beam_width:
            break
    if len(selected) < beam_width:
        selected.extend(overflow[:beam_width - len(selected)])
    return selected, len(counts)


# ---------------------------------------------------------------------------
# Main construction loop
# ---------------------------------------------------------------------------

def construct_approx(prob, bays, bay_weights, w1, w2, w3, *, beam_width=200,
                     shortlist_k=4, place_branch=2, block_branch=2,
                     rollback_window=4, rollback_budget=3,
                     weights=(1.0, 0.02, 1.0, 1.0), load_bin=None, pref_bin=None,
                     max_per_bucket=2, deadline=None, log=False):
    n_bays = len(bays)
    n_blocks = len(prob["blocks"])
    geo_scarcity = _static_geo_scarcity(prob, bays)
    avg_workload = sum(b["workload"] for b in prob["blocks"]) / max(1, n_blocks)
    load_bin = load_bin or max(1.0, avg_workload * 3)
    smax_total = sum(max(b["bay_preferences"]) for b in prob["blocks"])
    pref_bin = pref_bin or max(1.0, smax_total / max(1, n_blocks) * 5)

    beam = [BeamState(n_bays, n_blocks)]
    step = 0
    expansions = 0
    buckets_seen = 0
    t_start = time.monotonic()
    while any(s.remaining for s in beam):
        if deadline is not None and time.monotonic() > deadline:
            break
        step += 1
        children = []
        seen_sigs = set()
        for state in beam:
            expansions += _expand_state_approx(
                state, prob, bays, bay_weights, w1, w2, w3, geo_scarcity,
                weights, n_bays, shortlist_k, place_branch, block_branch,
                rollback_window, rollback_budget, seen_sigs, children)
        if not children:
            break
        beam, n_buckets = _select_beam(children, beam_width, load_bin, pref_bin,
                                       n_bays, max_per_bucket)
        buckets_seen = max(buckets_seen, n_buckets)
        if log and step % 20 == 0:
            done = sum(1 for s in beam if not s.remaining)
            elapsed = time.monotonic() - t_start
            print(f"  step {step}: beam={len(beam)} buckets={n_buckets} "
                  f"best_cost={beam[0].cost:.1f} done={done} "
                  f"exp/s={expansions / max(1e-6, elapsed):.0f}", file=sys.stderr)
    complete = [s for s in beam if not s.remaining]
    stats = dict(steps=step, expansions=expansions,
                effective_beam=len(beam), buckets_seen=buckets_seen,
                elapsed=time.monotonic() - t_start)
    return (complete if complete else beam), stats


def _expand_state_approx(state, prob, bays, bay_weights, w1, w2, w3, geo_scarcity,
                         weights, n_bays, shortlist_k, place_branch, block_branch,
                         rollback_window, rollback_budget, seen_sigs, out):
    if not state.remaining:
        out.append(state)
        return 0
    shortlist = _shortlist(state, prob, bay_weights, w1, w2, w3, geo_scarcity,
                           weights, n_bays, shortlist_k)
    if not shortlist:
        out.append(state)
        return 0
    exact = []  # (exact_regret, bid, opts)
    n_exact_calls = 0
    for bid in shortlist:
        opts = _block_options(state, prob, bays, bid, bay_weights, w1, w2, w3)
        n_exact_calls += 1
        if not opts:
            resolved = _resolve_stuck(state, prob, bays, bid, bay_weights, w1, w2,
                                      w3, rollback_window, rollback_budget)
            if not resolved:
                continue
            opts = resolved
        regret = _exact_regret(opts) or 0.0
        exact.append((regret, bid, opts))
    if not exact:
        return n_exact_calls  # dead branch -- every shortlisted block is stuck
    exact.sort(key=lambda t: -t[0])
    for _regret, _bid, opts in exact[:block_branch]:
        for _cost, a in _top_distinct(opts, place_branch):
            child = state.clone()
            _apply(child, prob, a, w1, w2, w3, bay_weights)
            if child.bay_sig in seen_sigs:
                continue
            seen_sigs.add(child.bay_sig)
            out.append(child)
    return n_exact_calls


# ---------------------------------------------------------------------------
# Matched-wall-clock comparison driver
# ---------------------------------------------------------------------------

def run_comparison(instance_path, budget_s, log=True):
    import pref_regret_beam as base

    with open(instance_path) as f:
        prob = json.load(f)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]

    results = {}

    # 1. plain-EDD baseline (frontier_pool=1), matched wall budget.
    M._blk_memo.clear()
    t0 = time.monotonic()
    states = base.construct(prob, bays, bay_weights, w1, w2, w3,
                            beam_width=60, place_branch=8, frontier_pool=1,
                            weights=(1.0, 300.0, 1.0, 1.0),
                            deadline=t0 + budget_s, log=log)
    results["plain_edd"] = _summarize(prob, states, time.monotonic() - t0,
                                      len(states), None)

    # 2. exact-regret baseline (frontier_pool=8), matched wall budget.
    M._blk_memo.clear()
    t0 = time.monotonic()
    states = base.construct(prob, bays, bay_weights, w1, w2, w3,
                            beam_width=8, place_branch=3, frontier_pool=8,
                            weights=(1.0, 0.02, 1.0, 1.0),
                            deadline=t0 + budget_s, log=log)
    results["exact_regret"] = _summarize(prob, states, time.monotonic() - t0,
                                        len(states), None)

    # 3. approximate-regret two-stage frontier, matched wall budget.
    M._blk_memo.clear()
    t0 = time.monotonic()
    states, stats = construct_approx(prob, bays, bay_weights, w1, w2, w3,
                                    beam_width=200, shortlist_k=4,
                                    place_branch=2, block_branch=2,
                                    weights=(1.0, 0.02, 1.0, 1.0),
                                    deadline=t0 + budget_s, log=log)
    results["approx_regret"] = _summarize(prob, states, time.monotonic() - t0,
                                         stats["effective_beam"], stats)
    return results


def _summarize(prob, states, elapsed, effective_beam, stats):
    n_complete = sum(1 for s in states if not s.remaining)
    best = None
    for s in states:
        r = score_complete(prob, s)
        if r is None:
            continue
        obj, rc, _sol = r
        if best is None or obj < best[0]:
            best = (obj, rc["obj1"], rc["obj2"], rc["obj3"])
    return dict(elapsed=elapsed, n_states=len(states), n_complete=n_complete,
               effective_beam=effective_beam, best=best, stats=stats)


if __name__ == "__main__":
    inst = sys.argv[1]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    out = run_comparison(inst, budget)
    for name, r in out.items():
        print(f"=== {name} ===")
        print(f"  elapsed={r['elapsed']:.1f}s states={r['n_states']} "
              f"complete={r['n_complete']} effective_beam={r['effective_beam']}")
        if r["stats"]:
            print(f"  stats={r['stats']}")
        if r["best"]:
            obj, z1, z2, z3 = r["best"]
            print(f"  best obj={obj:.1f} Z1={z1} Z2={z2} Z3={z3}")
        else:
            print("  NO FEASIBLE COMPLETE STATE")
