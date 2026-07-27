"""Spatially diverse top-k placement branching for the from-empty EDD beam
constructor (round 3 of the pref_regret_beam research line; see REPORT.md).

Rounds 1-2 closed the block-SELECTION axis: plain EDD next-block choice beats both
exact and cheap-approximate regret-based selection at every matched beam width
tested (round 2's kill rule). Round 1 also showed plain EDD + wide beam plateaus
hard past beam~60 (955k @24 -> 920k @80 -> 911,901 @150-200, flat) because each
chosen block exposes too few genuinely distinct branches: the old `_expand_state`
kept only the single BEST feasible placement per (bay, orientation), so branching
factor was capped at roughly n_bays x n_orientations regardless of place_branch.

This round keeps EDD ordering exactly as-is and instead diversifies WITHIN each
(bay, orientation) group: instead of one placement per group, keep up to
`spatial_k` topologically distinct placements --
  1. the single best (by marginal weighted objective) -- guarantees the old
     single-best behavior is always a branch, so this variant can never do worse
     than plain EDD's existing candidate set at the SAME cost ranking;
  2. the earliest-feasible-entry placement with a materially different position
     (not just a cheaper tie in the same spot);
  3. the maximum-clearance placement (most open space from crane paths / other
     placed blocks / bay walls) among the remaining materially-distinct positions --
     a proxy for "keeps future tight blocks free," since clearance is what a later,
     harder-to-place block will need.
"Materially distinct" = a different coarse (x, y) grid bucket (SPATIAL_GRID units),
not a different candidate index with an near-identical position.

State-level dedup uses `BeamState.spatial_sig` (bay_id + coarse x/y bucket per
placed block) instead of the coarser `bay_sig` (bay_id only) the EDD/regret paths
use -- this is the "spatial occupancy signature" the task asks for, so two states
that differ only by a sub-grid position jitter collapse, but two states that
genuinely occupy different regions of the bay both survive.

Reuses BeamState/_apply/_resolve_stuck/score_complete from pref_regret_beam.py
(shared geometry/checker plumbing); does not touch block ordering (EDD, unchanged)
or import/repair a v102 incumbent.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from collections import Counter

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, Block  # noqa: E402

from pref_regret_beam import BeamState, _apply, _resolve_stuck, _z2, score_complete  # noqa: E402

SPATIAL_GRID = 4.0  # coarse (x, y) bucket size for "materially distinct" positions


# ---------------------------------------------------------------------------
# Grouped candidate enumeration: same geometry/slot/feasibility primitives as
# pref_regret_beam._block_options, but kept grouped by (bay, orientation) so we
# can pick multiple topologically distinct survivors per group instead of one.
# ---------------------------------------------------------------------------

def _enumerate_by_group(state: BeamState, prob, bays, bid, bay_weights, w1, w2, w3):
    bd = prob["blocks"][bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    smax = max(bd["bay_preferences"])
    groups = {}
    for j, bay in enumerate(bays):
        active = [
            blk for blk, (_e, xt) in zip(state.placed[j], state.schedules[j])
            if xt > rel
        ]
        aabbs = [b.bounding_rect() for b in active]
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            if (math.ceil(-bb[0]) > math.floor(bay.width - bb[2])
                    or math.ceil(-bb[1]) > math.floor(bay.height - bb[3])):
                continue
            positions = M._gen_candidates(bay, active, aabbs, bb)
            items = []
            for px, py in positions:
                blk = Block(bid, bd, px, py, oi)
                if not bay.contains_block(blk):
                    continue
                slot = bg._find_earliest_slot(
                    blk, bay, state.placed[j], state.schedules[j], rel, proc)
                if slot is None or slot[0] is None:
                    continue
                entry, exit_t = int(slot[0]), int(slot[1])
                a = {"block_id": bid, "bay_id": j, "x": int(px), "y": int(py),
                     "orient_idx": oi, "entry": entry, "exit": exit_t}
                if not M._incr_feasible_insert(prob, bays, state.assignments, bid, a):
                    continue
                new_loads = list(state.loads)
                new_loads[j] += bd["workload"]
                pref = smax - bd["bay_preferences"][j]
                tardy = max(0, exit_t - due)
                cost = w1 * tardy + w2 * _z2(new_loads, bay_weights) + w3 * pref
                items.append((cost, a))
            if items:
                items.sort(key=lambda t: t[0])
                groups[(j, oi)] = dict(bb=bb, aabbs=aabbs, bay=bay, items=items)
    return groups


# ---------------------------------------------------------------------------
# Topologically distinct alternatives within one (bay, orientation) group
# ---------------------------------------------------------------------------

def _sig(a, grid):
    return (round(a["x"] / grid), round(a["y"] / grid))


def _clearance(a, bb, aabbs, bay):
    """Min gap from this placement's footprint to the bay walls or any other
    active block's bounding box -- a proxy for how much open room (crane
    clearance / future placement room) this position leaves behind."""
    x0, y0 = a["x"] + bb[0], a["y"] + bb[1]
    x1, y1 = a["x"] + bb[2], a["y"] + bb[3]
    gaps = [x0, bay.width - x1, y0, bay.height - y1]
    for ox0, oy0, ox1, oy1 in aabbs:
        dx = max(ox0 - x1, x0 - ox1, 0.0)
        dy = max(oy0 - y1, y0 - oy1, 0.0)
        gaps.append(math.hypot(dx, dy))
    return min(gaps) if gaps else 0.0


def _select_alternatives(group, k, grid):
    """Up to k (type_label, cost, assignment) tuples: 'best' is always first
    (guarantees the pre-existing single-best behavior is always a branch);
    'entry' is the earliest-feasible-entry placement at a materially different
    position; 'clear' is the maximum-clearance placement among what remains.
    Alternatives are chosen by TOPOLOGY (distinct grid bucket), not by taking
    the next-cheapest score, which the task explicitly warns is often just a
    tiny position jitter of the same corner."""
    items = group["items"]
    if not items:
        return []
    chosen = [("best", items[0][0], items[0][1])]
    sigs = {_sig(items[0][1], grid)}
    if k >= 2:
        for cost, a in sorted(items, key=lambda t: (t[1]["entry"], t[0])):
            s = _sig(a, grid)
            if s not in sigs:
                chosen.append(("entry", cost, a))
                sigs.add(s)
                break
    if k >= 3:
        best_clear = None
        for cost, a in items:
            s = _sig(a, grid)
            if s in sigs:
                continue
            clear = _clearance(a, group["bb"], group["aabbs"], group["bay"])
            if best_clear is None or clear > best_clear[0]:
                best_clear = (clear, cost, a, s)
        if best_clear is not None:
            chosen.append(("clear", best_clear[1], best_clear[2]))
            sigs.add(best_clear[3])
    return chosen[:k]


# ---------------------------------------------------------------------------
# EDD next-block choice (UNCHANGED ordering -- strict earliest-due-date)
# ---------------------------------------------------------------------------

def _next_edd_block(remaining, prob):
    # Tie-break matches pref_regret_beam.py's frontier_pool=1 reference exactly
    # (due_date, then slack, then block id) so spatial_k=1 reproduces the same
    # construction order as the 911,901 reference, not a differently-tie-broken one.
    return min(remaining, key=lambda b: (
        prob["blocks"][b]["due_date"],
        prob["blocks"][b]["due_date"] - prob["blocks"][b]["release_time"]
        - prob["blocks"][b]["processing_time"], b))


def _apply_spatial(state, prob, a, w1, w2, w3, bay_weights, grid):
    _apply(state, prob, a, w1, w2, w3, bay_weights)
    key = (a["bay_id"],) + _sig(a, grid)
    state.spatial_sig = state.spatial_sig + (key,)


# ---------------------------------------------------------------------------
# Beam construction
# ---------------------------------------------------------------------------

def construct_spatial(prob, bays, bay_weights, w1, w2, w3, *, beam_width=60,
                      spatial_k=1, max_groups=8, grid=SPATIAL_GRID,
                      rollback_window=4, rollback_budget=3, deadline=None,
                      log=False):
    n_bays = len(bays)
    n_blocks = len(prob["blocks"])
    beam = [BeamState(n_bays, n_blocks)]
    step = 0
    expansions = 0
    type_survivors = Counter()   # beam survival by alternative type
    depth_sigs = []              # unique spatial signatures per depth (children pool)
    group_alt_counts = []        # alternatives actually offered per (bay,orient) group
    t_start = time.monotonic()
    while any(s.remaining for s in beam):
        if deadline is not None and time.monotonic() > deadline:
            break
        step += 1
        children = []
        seen_sigs = set()
        for state in beam:
            n_exp = _expand_state_spatial(
                state, prob, bays, bay_weights, w1, w2, w3, spatial_k, max_groups,
                grid, rollback_window, rollback_budget, seen_sigs, children,
                group_alt_counts)
            expansions += n_exp
        if not children:
            break
        depth_sigs.append(len({c.spatial_sig for c in children}))
        children.sort(key=lambda s: s.cost)
        beam = children[:beam_width]
        for s in beam:
            if s.history:
                type_survivors[s.history[-1].get("_alt_type", "?")] += 1
        if log and step % 20 == 0:
            done = sum(1 for s in beam if not s.remaining)
            elapsed = time.monotonic() - t_start
            print(f"  step {step}: beam={len(beam)} best_cost={beam[0].cost:.1f} "
                  f"done={done} exp/s={expansions / max(1e-6, elapsed):.0f} "
                  f"uniq_sigs={depth_sigs[-1]}", file=sys.stderr)
    complete = [s for s in beam if not s.remaining]
    avg_alts = (sum(group_alt_counts) / len(group_alt_counts)) if group_alt_counts else 0.0
    stats = dict(steps=step, expansions=expansions, effective_beam=len(beam),
                elapsed=time.monotonic() - t_start,
                avg_alternatives_per_group=avg_alts,
                unique_spatial_sigs_per_depth=depth_sigs,
                beam_survival_by_type=dict(type_survivors))
    return (complete if complete else beam), stats


def _expand_state_spatial(state, prob, bays, bay_weights, w1, w2, w3, spatial_k,
                          max_groups, grid, rollback_window, rollback_budget,
                          seen_sigs, out, group_alt_counts):
    if not state.remaining:
        out.append(state)
        return 0
    bid = _next_edd_block(state.remaining, prob)
    groups = _enumerate_by_group(state, prob, bays, bid, bay_weights, w1, w2, w3)
    n_calls = 1
    if not groups:
        resolved = _resolve_stuck(state, prob, bays, bid, bay_weights, w1, w2, w3,
                                  rollback_window, rollback_budget)
        if not resolved:
            return n_calls  # dead branch
        groups = _enumerate_by_group(state, prob, bays, bid, bay_weights, w1, w2, w3)
        if not groups:
            return n_calls
    # Cap to the `max_groups` cheapest (bay, orientation) groups per state -- matches
    # the 911,901 reference's place_branch=8, so spatial_k only adds alternatives
    # WITHIN this fixed per-state budget instead of changing the budget itself.
    ranked_groups = sorted(groups.values(), key=lambda g: g["items"][0][0])[:max_groups]
    for group in ranked_groups:
        alts = _select_alternatives(group, spatial_k, grid)
        group_alt_counts.append(len(alts))
        for alt_type, cost, a in alts:
            child = state.clone()
            _apply_spatial(child, prob, a, w1, w2, w3, bay_weights, grid)
            if child.spatial_sig in seen_sigs:
                continue
            seen_sigs.add(child.spatial_sig)
            child.history[-1] = dict(child.history[-1], _alt_type=alt_type)
            out.append(child)
    return n_calls


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def run_variant(instance_path, budget_s, spatial_k, beam_width=60, log=True):
    with open(instance_path) as f:
        prob = json.load(f)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    M._blk_memo.clear()
    t0 = time.monotonic()
    states, stats = construct_spatial(prob, bays, bay_weights, w1, w2, w3,
                                      beam_width=beam_width, spatial_k=spatial_k,
                                      deadline=t0 + budget_s, log=log)
    n_complete = sum(1 for s in states if not s.remaining)
    best = None
    for s in states:
        r = score_complete(prob, s)
        if r is None:
            continue
        obj, rc, _sol = r
        if best is None or obj < best[0]:
            best = (obj, rc["obj1"], rc["obj2"], rc["obj3"])
    return dict(spatial_k=spatial_k, elapsed=time.monotonic() - t0,
               n_states=len(states), n_complete=n_complete, best=best, stats=stats)


if __name__ == "__main__":
    inst = sys.argv[1]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 120.0
    ks = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else [1, 2, 3]
    for k in ks:
        print(f"=== spatial_k={k} ===")
        r = run_variant(inst, budget, k)
        print(f"  elapsed={r['elapsed']:.1f}s states={r['n_states']} "
              f"complete={r['n_complete']}")
        print(f"  avg_alts/group={r['stats']['avg_alternatives_per_group']:.2f} "
              f"beam_survival_by_type={r['stats']['beam_survival_by_type']}")
        if r["best"]:
            obj, z1, z2, z3 = r["best"]
            print(f"  best obj={obj:.1f} Z1={z1} Z2={z2} Z3={z3}")
        else:
            print("  NO FEASIBLE COMPLETE STATE")
