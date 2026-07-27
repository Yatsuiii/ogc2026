"""Preference-anchor constructor portfolio (round 6 of the pref_regret_beam
research line; see REPORT.md for rounds 1-5).

Round 5 composed the frozen from-empty constructor with v102's proven settlement
engine and got 885,235 (Z1=4, Z2=2101, Z3=2064) -- a 2.9% gain over the raw 911,901,
short of both the 5% and 796,024 gates. Decomposing that objective:
  tardiness  13,333 * 4  =  53,332
  workload   3 * 2101    =   6,303
  preference 400 * 2064  = 825,600
Preference dominates almost entirely. Generic beam diversity (rounds 2-4) failed
because it perturbs the WHOLE trajectory to chase a diffuse signal. This round
targets the concentrated signal directly: the settled solution's specific
preference-deficit blocks (29 of them, deficit = max(bay_preferences) -
preference[current_bay], summing to exactly 2064 -- confirmed against the settled
solution before writing any code here).

This module does NOT modify the frozen constructor (`pref_regret_beam.py`) or the
settlement engine. It reuses the frozen construct() logic verbatim (BeamState,
_apply, _choose_next with frontier_pool=1 i.e. strict EDD, _resolve_stuck,
place_branch=8 distinct-(bay,orientation) capping, bay_sig dedup, pure cost-sort,
beam_width=60) via a thin wrapper that ONLY restricts, for one or more designated
"anchor" blocks, which BAY their candidate options may come from -- position,
orientation, and timing stay fully open, and every other block is placed by
identical, unmodified EDD logic. This is a full from-empty reconstruction around a
preference commitment, not a relocation of the settled incumbent.

The eventual algorithmic rule (once/if this basin is validated) would select
anchors dynamically from preference deficits on a reference solution -- exactly
what `_rank_anchor_candidates` below does. Block IDs are only used here, inside the
diagnostic harness, to run the per-anchor experiments; no instance ID or hardcoded
block list is baked into the constructor itself.
"""

from __future__ import annotations

import json
import os
import sys
import time
from itertools import combinations

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import _access_graph as access  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

import pref_regret_beam as P  # noqa: E402

FROZEN = dict(beam_width=60, place_branch=8,
             weights=(1.0, 300.0, 1.0, 1.0))  # weights moot under frontier_pool=1


# ---------------------------------------------------------------------------
# Diagnostic-only: rank anchor candidates from a reference (settled) solution.
# Instance-specific block IDs only ever appear as the OUTPUT of this function,
# never hardcoded; the rule (preference deficit) is the generalizable part.
# ---------------------------------------------------------------------------

def _bay_of_block(sol):
    bay_of = {}
    for _t, ops in sol["operations"].items():
        for op in ops:
            if op["type"] == "ENTRY":
                bay_of[op["block_id"]] = op["bay_id"]
    return bay_of


def rank_anchor_candidates(prob, reference_sol, top_n=12):
    bay_of = _bay_of_block(reference_sol)
    deficits = []
    for bid, bd in enumerate(prob["blocks"]):
        cur_bay = bay_of.get(bid)
        if cur_bay is None:
            continue
        smax = max(bd["bay_preferences"])
        deficit = smax - bd["bay_preferences"][cur_bay]
        if deficit > 0:
            preferred_bay = bd["bay_preferences"].index(smax)
            deficits.append(dict(block_id=bid, deficit=deficit, current_bay=cur_bay,
                                preferred_bay=preferred_bay))
    deficits.sort(key=lambda d: -d["deficit"])
    return deficits[:top_n], sum(d["deficit"] for d in deficits)


# ---------------------------------------------------------------------------
# Anchored from-empty construction: identical to pref_regret_beam.construct's
# _expand_state, except candidate options for anchored blocks are filtered to
# their forced bay before the (bay, orientation) distinct-branch capping.
# Position, orientation, and timing within that bay are fully unrestricted.
# ---------------------------------------------------------------------------

def _anchored_options(state, prob, bays, bay_weights, w1, w2, w3, bid, opts,
                     forced_bay, rollback_window, rollback_budget):
    """`opts` filtered to `forced_bay` if this block is anchored; falls back to
    _resolve_stuck (re-filtered) if the forced bay has no legal slot right now.
    Returns [] for a dead branch."""
    if forced_bay is not None:
        opts = [o for o in opts if o[1]["bay_id"] == forced_bay]
    if opts:
        return opts
    resolved = P._resolve_stuck(state, prob, bays, bid, bay_weights, w1, w2, w3,
                                rollback_window, rollback_budget)
    if resolved and forced_bay is not None:
        resolved = [o for o in resolved if o[1]["bay_id"] == forced_bay]
    return resolved or []


def _expand_state_anchored(state, prob, bays, bay_weights, w1, w2, w3, weights,
                           place_branch, rollback_window, rollback_budget, anchors,
                           seen_sigs, out):
    if not state.remaining:
        out.append(state)
        return
    bid, opts = P._choose_next(state, prob, bays, bay_weights, w1, w2, w3, weights,
                               frontier_pool=1)
    if bid is None:
        out.append(state)
        return
    forced_bay = anchors.get(bid) if anchors else None
    opts = _anchored_options(state, prob, bays, bay_weights, w1, w2, w3, bid, opts,
                             forced_bay, rollback_window, rollback_budget)
    if not opts:
        return  # dead branch: this anchor has no legal slot right now
    distinct, used_keys = [], set()
    for cost, a in opts:
        key = (a["bay_id"], a["orient_idx"])
        if key in used_keys:
            continue
        used_keys.add(key)
        distinct.append((cost, a))
        if len(distinct) >= place_branch:
            break
    for _cost, a in distinct:
        child = state.clone()
        P._apply(child, prob, a, w1, w2, w3, bay_weights)
        if child.bay_sig in seen_sigs:
            continue
        seen_sigs.add(child.bay_sig)
        out.append(child)


def construct_anchored(prob, bays, bay_weights, w1, w2, w3, anchors=None, *,
                       beam_width=60, place_branch=8, weights=(1.0, 300.0, 1.0, 1.0),
                       rollback_window=4, rollback_budget=3, deadline=None,
                       log=False):
    """`anchors`: dict[block_id] -> forced bay_id, or None/empty for the plain
    (unanchored) frozen constructor -- passing anchors={} reproduces round-1's
    911,901 exactly, since every other line of logic is untouched."""
    anchors = anchors or {}
    n_bays = len(bays)
    n_blocks = len(prob["blocks"])
    beam = [P.BeamState(n_bays, n_blocks)]
    step = 0
    while any(s.remaining for s in beam):
        if deadline is not None and time.monotonic() > deadline:
            break
        step += 1
        children = []
        seen_sigs = set()
        for state in beam:
            _expand_state_anchored(state, prob, bays, bay_weights, w1, w2, w3,
                                   weights, place_branch, rollback_window,
                                   rollback_budget, anchors, seen_sigs, children)
        if not children:
            break
        children.sort(key=lambda s: s.cost)
        beam = children[:beam_width]
        if log and step % 20 == 0:
            done = sum(1 for s in beam if not s.remaining)
            print(f"  step {step}: beam={len(beam)} best_cost={beam[0].cost:.1f} "
                  f"done={done}", file=sys.stderr)
    complete = [s for s in beam if not s.remaining]
    return complete if complete else beam


# ---------------------------------------------------------------------------
# One trial: from-empty construct with `anchors` forced, then settle, then keep
# the best fully-checked complete solution against the authoritative checker.
# ---------------------------------------------------------------------------

def run_trial(prob, bays, bay_weights, w1, w2, w3, anchors, construct_budget=55.0,
             settle_budget=60.0, log=False):
    M._blk_memo.clear()
    t0 = time.monotonic()
    states = construct_anchored(prob, bays, bay_weights, w1, w2, w3, anchors,
                               deadline=t0 + construct_budget, log=log, **FROZEN)
    raw_best = None
    for s in states:
        r = P.score_complete(prob, s)
        if r is None:
            continue
        obj, rc, sol = r
        if raw_best is None or obj < raw_best[0]:
            raw_best = (obj, rc, sol)
    if raw_best is None:
        return None
    raw_obj, raw_rc, raw_sol = raw_best
    t1 = time.monotonic()
    settled_sol, settled_rc = access.settle(prob, raw_sol, t1 + settle_budget)
    final_sol, final_rc = (settled_sol, settled_rc) \
        if settled_rc["feasible"] and settled_rc["objective"] < raw_obj \
        else (raw_sol, raw_rc)
    return dict(anchors=dict(anchors), raw=dict(objective=raw_obj, obj1=raw_rc["obj1"],
                                              obj2=raw_rc["obj2"], obj3=raw_rc["obj3"]),
               settled=dict(objective=settled_rc["objective"],
                          obj1=settled_rc["obj1"], obj2=settled_rc["obj2"],
                          obj3=settled_rc["obj3"], feasible=settled_rc["feasible"]),
               final=dict(objective=final_rc["objective"], obj1=final_rc["obj1"],
                        obj2=final_rc["obj2"], obj3=final_rc["obj3"]),
               sol=final_sol,
               elapsed_construct=t1 - t0, elapsed_settle=time.monotonic() - t1)


def _entry_exit_of(sol, bid):
    for t, ops in sol["operations"].items():
        for op in ops:
            if op["block_id"] == bid and op["type"] == "ENTRY":
                entry = int(t)
            if op["block_id"] == bid and op["type"] == "EXIT":
                exit_t = int(t)
    return entry, exit_t


def moved_blocks(reference_sol, trial_sol):
    ref_bay = _bay_of_block(reference_sol)
    new_bay = _bay_of_block(trial_sol)
    moved = [bid for bid in ref_bay if ref_bay.get(bid) != new_bay.get(bid)]
    return sorted(moved)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def main(instance_path, reference_settled_path, top_n=12, construct_budget=55.0,
        settle_budget=60.0):
    with open(instance_path) as f:
        prob = json.load(f)
    with open(reference_settled_path) as f:
        reference_sol = json.load(f)
    reference_rc = check_feasibility(prob, reference_sol)
    print(f"reference (settled): obj={reference_rc['objective']:.1f} "
          f"Z1={reference_rc['obj1']} Z2={reference_rc['obj2']} "
          f"Z3={reference_rc['obj3']}")

    candidates, total_deficit = rank_anchor_candidates(prob, reference_sol, top_n)
    w3 = prob["weights"]["w3"]
    print(f"\n{len(candidates)} anchor candidates (top {top_n}), "
          f"sum(deficit)*w3={total_deficit * w3:.0f} of Z3={reference_rc['obj3']}")
    for c in candidates:
        print(f"  block {c['block_id']}: deficit={c['deficit']} "
              f"current_bay={c['current_bay']} preferred_bay={c['preferred_bay']}")

    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    ref_obj = reference_rc["objective"]

    single_results = []
    print("\n=== single-anchor trials ===")
    for c in candidates:
        bid, pbay = c["block_id"], c["preferred_bay"]
        t0 = time.monotonic()
        result = run_trial(prob, bays, bay_weights, w1, w2, w3, {bid: pbay},
                          construct_budget=construct_budget,
                          settle_budget=settle_budget)
        elapsed = time.monotonic() - t0
        if result is None:
            print(f"block {bid} -> preferred bay {pbay}: NO FEASIBLE SOLUTION "
                  f"({elapsed:.1f}s)")
            continue
        moved = moved_blocks(reference_sol, result["sol"])
        entry, exit_t = _entry_exit_of(result["sol"], bid)
        pct = (ref_obj - result["final"]["objective"]) / ref_obj * 100
        print(f"block {bid} -> bay {pbay}: final={result['final']['objective']:.0f} "
              f"({pct:+.2f}%) Z1={result['final']['obj1']} Z2={result['final']['obj2']} "
              f"Z3={result['final']['obj3']} entry={entry} exit={exit_t} "
              f"moved_blocks={len(moved)} elapsed={elapsed:.1f}s")
        single_results.append(dict(block_id=bid, preferred_bay=pbay,
                                  pct_improvement=pct, moved_blocks=moved,
                                  entry=entry, exit=exit_t, **result))

    single_results.sort(key=lambda r: r["final"]["objective"])
    best_singles = single_results[:6]
    print(f"\nbest single anchor: block {best_singles[0]['block_id']} -> "
          f"{best_singles[0]['final']['objective']:.0f} "
          f"({best_singles[0]['pct_improvement']:+.2f}%)")

    escalate = best_singles[0]["pct_improvement"] >= 2.0
    pair_results = []
    if escalate and len(best_singles) >= 2:
        print("\n=== pair-anchor trials (top-6 singles) ===")
        for r1, r2 in combinations(best_singles, 2):
            anchors = {r1["block_id"]: r1["preferred_bay"],
                      r2["block_id"]: r2["preferred_bay"]}
            t0 = time.monotonic()
            result = run_trial(prob, bays, bay_weights, w1, w2, w3, anchors,
                              construct_budget=construct_budget,
                              settle_budget=settle_budget)
            elapsed = time.monotonic() - t0
            if result is None:
                print(f"pair ({r1['block_id']},{r2['block_id']}): "
                      f"NO FEASIBLE SOLUTION ({elapsed:.1f}s)")
                continue
            pct = (ref_obj - result["final"]["objective"]) / ref_obj * 100
            print(f"pair ({r1['block_id']},{r2['block_id']}): "
                  f"final={result['final']['objective']:.0f} ({pct:+.2f}%) "
                  f"Z1={result['final']['obj1']} Z2={result['final']['obj2']} "
                  f"Z3={result['final']['obj3']} elapsed={elapsed:.1f}s")
            pair_results.append(dict(anchors=anchors, pct_improvement=pct, **result))
    else:
        print(f"\nbest single anchor improvement {best_singles[0]['pct_improvement']:.2f}%"
              f" < 2% -- skipping pair escalation per the task's rule")

    all_results = single_results + pair_results
    overall_best = min(all_results, key=lambda r: r["final"]["objective"]) \
        if all_results else None
    print("\n=== SUMMARY ===")
    if overall_best is not None:
        obj = overall_best["final"]["objective"]
        pct = (ref_obj - obj) / ref_obj * 100
        print(f"overall best: obj={obj:.0f} ({pct:+.2f}% vs {ref_obj:.0f}) "
              f"Z1={overall_best['final']['obj1']} Z2={overall_best['final']['obj2']} "
              f"Z3={overall_best['final']['obj3']}")
        print(f"clears 796,024 gate: {obj <= 796024}")
        print(f"clears 5% improvement gate: {pct >= 5.0}")
    return dict(reference=reference_rc, candidates=candidates,
               single_results=single_results, pair_results=pair_results,
               overall_best=overall_best)


if __name__ == "__main__":
    inst = sys.argv[1]
    ref_sol_path = sys.argv[2]
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    cbudget = float(sys.argv[4]) if len(sys.argv) > 4 else 55.0
    sbudget = float(sys.argv[5]) if len(sys.argv) > 5 else 60.0
    main(inst, ref_sol_path, top_n, cbudget, sbudget)
