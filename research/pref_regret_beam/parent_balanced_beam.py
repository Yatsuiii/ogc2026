"""Parent-balanced bay-assignment beam selection (round 4 of the pref_regret_beam
research line; see REPORT.md for rounds 1-3).

Round 3 found that the ONLY thing distinguishing the 911,901 reference from every
worse variant tried since is which dimension of diversity survives in the beam: the
reference's `bay_sig` dedup (bay choice only, no orientation/position) incidentally
protects across-PARENT bay-assignment diversity, while every attempt to add
per-block diversity (regret ordering, spatial placement alternatives) instead spent
the same fixed beam budget on near-duplicate offspring of a few cheap parents,
crowding out that protected dimension and making things worse.

This round tests that finding directly instead of inferring it: it changes ONLY the
beam's SURVIVOR SELECTION (which children survive into the next beam), leaving
block ordering (strict EDD), per-parent candidate generation (single-best per
(bay, orientation), capped at place_branch=8, exactly as in
`pref_regret_beam._expand_state`), the coarse `bay_sig` dedup, and beam_width=60 all
completely unchanged. Where the original `construct()` just does
`children.sort(key=cost)[:beam_width]` (pure global cost-sort, which lets any one
cheap parent's several children dominate the whole beam), this module explicitly
balances survivors across distinct PARENT states first, before falling back to
cost-order fill.

Three survivor-selection modes (all share the same base parent-balance mechanism):
  - "balance": pass 1 keeps the single best child from every distinct parent (as
    many parents represented as possible); pass 2 fills any remaining beam slots
    with the next-best remaining children, capped at 2 survivors per parent.
  - "coverage": on top of "balance", a coverage pass runs FIRST (after the anchor)
    to guarantee a soft minimum share of survivors choose the currently
    under-represented bay(s) for this block, so one bay's lower cost this step can't
    starve the other bay's branch out of the beam entirely.
  - "load_pref": on top of "balance", pass 1's parent order is round-robined across
    coarse (per-bay cumulative load, cumulative preference-deficit) buckets instead
    of pure cost order, so parents that have taken a genuinely different
    load/preference path so far get priority over near-duplicates of the cheapest
    parent's path.
In all three, the single globally cheapest child is always kept (the "anchor"),
guaranteeing this can never do worse than a pure greedy walk would on its own best
path.

Reuses BeamState/_apply/_choose_next/_resolve_stuck/score_complete from
pref_regret_beam.py; does not touch block ordering, candidate generation, or the
`bay_sig` dedup semantics (no `spatial_sig` is used here per the task's instruction).
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import _v95_core as M  # noqa: E402
from utils import Bay  # noqa: E402

from pref_regret_beam import (  # noqa: E402
    BeamState, _apply, _choose_next, _resolve_stuck, score_complete,
)


# ---------------------------------------------------------------------------
# Per-parent candidate generation: IDENTICAL to pref_regret_beam._expand_state's
# per-state branch generation (strict EDD via frontier_pool=1, single-best per
# (bay, orientation) capped at place_branch, bay_sig dedup GLOBAL across the whole
# step's pool) -- the only thing NOT reused from _expand_state is the final
# `children.append` into an undifferentiated pool; here every child is tagged with
# its parent index and chosen bay so survivor selection can balance across them.
# ---------------------------------------------------------------------------

_EDD_WEIGHTS = (1.0, 300.0, 1.0, 1.0)  # moot: frontier_pool=1 never uses these


def _branch_assignments(state, prob, bays, bay_weights, w1, w2, w3, place_branch,
                        rollback_window, rollback_budget):
    """Up to `place_branch` distinct (bay, orientation) assignments for this
    state's single EDD-chosen next block -- identical logic to
    pref_regret_beam._expand_state, just returning assignments instead of
    directly appending cloned children."""
    bid, opts = _choose_next(state, prob, bays, bay_weights, w1, w2, w3,
                             _EDD_WEIGHTS, frontier_pool=1)
    if bid is None:
        return None
    if not opts:
        opts = _resolve_stuck(state, prob, bays, bid, bay_weights, w1, w2, w3,
                              rollback_window, rollback_budget)
        if not opts:
            return []
    distinct, used_keys = [], set()
    for cost, a in opts:
        key = (a["bay_id"], a["orient_idx"])
        if key in used_keys:
            continue
        used_keys.add(key)
        distinct.append((cost, a))
        if len(distinct) >= place_branch:
            break
    return distinct


def _generate_tagged_children(beam, prob, bays, bay_weights, w1, w2, w3,
                              place_branch, rollback_window, rollback_budget):
    tagged = []
    seen_sigs = set()
    for pi, state in enumerate(beam):
        if not state.remaining:
            tagged.append((pi, None, state))
            continue
        distinct = _branch_assignments(state, prob, bays, bay_weights, w1, w2, w3,
                                       place_branch, rollback_window,
                                       rollback_budget)
        if distinct is None:
            tagged.append((pi, None, state))
            continue
        for _cost, a in distinct:
            child = state.clone()
            _apply(child, prob, a, w1, w2, w3, bay_weights)
            if child.bay_sig in seen_sigs:
                continue
            seen_sigs.add(child.bay_sig)
            tagged.append((pi, a["bay_id"], child))
    return tagged


# ---------------------------------------------------------------------------
# Survivor selection
# ---------------------------------------------------------------------------

def _best_per_parent(tagged):
    best = {}
    for pi, bay, c in tagged:
        if pi not in best or c.cost < best[pi][2].cost:
            best[pi] = (pi, bay, c)
    return best


def _fill_capped(survivors, seen_ids, per_parent, ordered_all, beam_width, cap):
    if len(survivors) < beam_width:
        for pi, bay, c in ordered_all:
            if len(survivors) >= beam_width:
                break
            if id(c) in seen_ids or per_parent[pi] >= cap:
                continue
            survivors.append((pi, bay, c))
            seen_ids.add(id(c))
            per_parent[pi] += 1
    if len(survivors) < beam_width:  # last resort: ignore the cap entirely
        for pi, bay, c in ordered_all:
            if len(survivors) >= beam_width:
                break
            if id(c) in seen_ids:
                continue
            survivors.append((pi, bay, c))
            seen_ids.add(id(c))


def _select_balance(tagged, beam_width, cap_per_parent=2):
    ordered_all = sorted(tagged, key=lambda t: t[2].cost)
    anchor = ordered_all[0]
    survivors = [anchor]
    seen_ids = {id(anchor[2])}
    per_parent = Counter({anchor[0]: 1})
    ordered_parents = sorted(_best_per_parent(tagged).values(),
                             key=lambda t: t[2].cost)
    for pi, bay, c in ordered_parents:
        if len(survivors) >= beam_width:
            break
        if id(c) in seen_ids:
            continue
        survivors.append((pi, bay, c))
        seen_ids.add(id(c))
        per_parent[pi] += 1
    _fill_capped(survivors, seen_ids, per_parent, ordered_all, beam_width,
                cap_per_parent)
    return survivors[:beam_width]


def _cover_bays(survivors, seen_ids, per_parent, ordered_all, n_bays, beam_width,
               cap_per_parent, target_min):
    """Force in the cheapest not-yet-survived candidates per bay until each bay
    has at least `target_min` survivors, so one bay's lower cost this step can't
    starve the other bay's branch out of the beam entirely."""
    by_bay = defaultdict(list)
    for pi, bay, c in ordered_all:
        if bay is not None:
            by_bay[bay].append((pi, bay, c))
    bay_count = Counter(bay for pi, bay, c in survivors if bay is not None)
    for b in range(n_bays):
        for pi, bay, c in by_bay.get(b, []):
            if bay_count[b] >= target_min or len(survivors) >= beam_width:
                break
            if id(c) in seen_ids or per_parent[pi] >= cap_per_parent:
                continue
            survivors.append((pi, bay, c))
            seen_ids.add(id(c))
            per_parent[pi] += 1
            bay_count[b] += 1


def _select_coverage(tagged, beam_width, n_bays, cap_per_parent=2,
                     coverage_frac=0.15):
    ordered_all = sorted(tagged, key=lambda t: t[2].cost)
    anchor = ordered_all[0]
    survivors = [anchor]
    seen_ids = {id(anchor[2])}
    per_parent = Counter({anchor[0]: 1})
    target_min = max(1, int(beam_width * coverage_frac))
    _cover_bays(survivors, seen_ids, per_parent, ordered_all, n_bays, beam_width,
               cap_per_parent, target_min)
    ordered_parents = sorted(_best_per_parent(tagged).values(),
                             key=lambda t: t[2].cost)
    for pi, bay, c in ordered_parents:
        if len(survivors) >= beam_width:
            break
        if id(c) in seen_ids:
            continue
        survivors.append((pi, bay, c))
        seen_ids.add(id(c))
        per_parent[pi] += 1
    _fill_capped(survivors, seen_ids, per_parent, ordered_all, beam_width,
                cap_per_parent)
    return survivors[:beam_width]


def _load_pref_bucket(state, load_bin, pref_bin, n_bays):
    load_sig = tuple(int(state.loads[j] // load_bin) for j in range(n_bays))
    return (load_sig, int(state.pref_deficit_sum // pref_bin))


def _select_load_pref(tagged, beam_width, load_bin, pref_bin, n_bays,
                      cap_per_parent=2):
    ordered_all = sorted(tagged, key=lambda t: t[2].cost)
    anchor = ordered_all[0]
    survivors = [anchor]
    seen_ids = {id(anchor[2])}
    per_parent = Counter({anchor[0]: 1})
    buckets = defaultdict(list)
    for pi, bay, c in _best_per_parent(tagged).values():
        buckets[_load_pref_bucket(c, load_bin, pref_bin, n_bays)].append((pi, bay, c))
    for lst in buckets.values():
        lst.sort(key=lambda t: t[2].cost)
    order = []
    while any(buckets.values()):
        for k in list(buckets.keys()):
            if buckets[k]:
                order.append(buckets[k].pop(0))
    for pi, bay, c in order:
        if len(survivors) >= beam_width:
            break
        if id(c) in seen_ids:
            continue
        survivors.append((pi, bay, c))
        seen_ids.add(id(c))
        per_parent[pi] += 1
    _fill_capped(survivors, seen_ids, per_parent, ordered_all, beam_width,
                cap_per_parent)
    return survivors[:beam_width]


def _entropy(counter):
    total = sum(counter.values())
    if total == 0:
        return 0.0
    h = 0.0
    for n in counter.values():
        p = n / total
        if p > 0:
            h -= p * math.log2(p)
    return h


# ---------------------------------------------------------------------------
# Main construction loop
# ---------------------------------------------------------------------------

def construct_parent_balanced(prob, bays, bay_weights, w1, w2, w3, *,
                              beam_width=60, place_branch=8, mode="balance",
                              rollback_window=4, rollback_budget=3,
                              deadline=None, log=False):
    n_bays = len(bays)
    n_blocks = len(prob["blocks"])
    avg_workload = sum(b["workload"] for b in prob["blocks"]) / max(1, n_blocks)
    load_bin = max(1.0, avg_workload * 3)
    smax_total = sum(max(b["bay_preferences"]) for b in prob["blocks"])
    pref_bin = max(1.0, smax_total / max(1, n_blocks) * 5)

    beam = [BeamState(n_bays, n_blocks)]
    step = 0
    parent_survival, bay_entropy, unique_bay_sigs = [], [], []
    t_start = time.monotonic()
    while any(s.remaining for s in beam):
        if deadline is not None and time.monotonic() > deadline:
            break
        step += 1
        tagged = _generate_tagged_children(beam, prob, bays, bay_weights, w1, w2, w3,
                                           place_branch, rollback_window,
                                           rollback_budget)
        if not tagged:
            break
        if mode == "balance":
            survivors = _select_balance(tagged, beam_width)
        elif mode == "coverage":
            survivors = _select_coverage(tagged, beam_width, n_bays)
        elif mode == "load_pref":
            survivors = _select_load_pref(tagged, beam_width, load_bin, pref_bin,
                                          n_bays)
        else:
            raise ValueError(mode)
        beam = [c for _pi, _bay, c in survivors]
        parent_survival.append(len({pi for pi, _bay, _c in survivors}))
        bay_entropy.append(_entropy(Counter(bay for _pi, bay, _c in survivors
                                            if bay is not None)))
        unique_bay_sigs.append(len({c.bay_sig for c in beam}))
        if log and step % 20 == 0:
            done = sum(1 for s in beam if not s.remaining)
            print(f"  step {step}: beam={len(beam)} best_cost={beam[0].cost:.1f} "
                  f"done={done} parents={parent_survival[-1]} "
                  f"entropy={bay_entropy[-1]:.2f}", file=sys.stderr)
    complete = [s for s in beam if not s.remaining]
    stats = dict(steps=step, elapsed=time.monotonic() - t_start,
                parent_survival_per_depth=parent_survival,
                bay_entropy_per_depth=bay_entropy,
                unique_bay_sigs_per_depth=unique_bay_sigs)
    return (complete if complete else beam), stats


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def run_variant(instance_path, budget_s, mode, beam_width=60, log=True):
    with open(instance_path) as f:
        prob = json.load(f)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    M._blk_memo.clear()
    t0 = time.monotonic()
    states, stats = construct_parent_balanced(prob, bays, bay_weights, w1, w2, w3,
                                              beam_width=beam_width, mode=mode,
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
    return dict(mode=mode, elapsed=time.monotonic() - t0, n_states=len(states),
               n_complete=n_complete, best=best, stats=stats)


if __name__ == "__main__":
    inst = sys.argv[1]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 100.0
    modes = sys.argv[3].split(",") if len(sys.argv) > 3 else ["balance", "coverage",
                                                              "load_pref"]
    for mode in modes:
        print(f"=== mode={mode} ===")
        r = run_variant(inst, budget, mode)
        print(f"  elapsed={r['elapsed']:.1f}s states={r['n_states']} "
              f"complete={r['n_complete']}")
        ps = r["stats"]["parent_survival_per_depth"]
        be = r["stats"]["bay_entropy_per_depth"]
        ub = r["stats"]["unique_bay_sigs_per_depth"]
        if ps:
            print(f"  parent_survival: start={ps[0]} mid={ps[len(ps) // 2]} "
                  f"end={ps[-1]} avg={sum(ps) / len(ps):.1f}")
            print(f"  bay_entropy: start={be[0]:.2f} mid={be[len(be) // 2]:.2f} "
                  f"end={be[-1]:.2f}")
            print(f"  unique_bay_sigs: start={ub[0]} mid={ub[len(ub) // 2]} "
                  f"end={ub[-1]}")
        if r["best"]:
            obj, z1, z2, z3 = r["best"]
            print(f"  best obj={obj:.1f} Z1={z1} Z2={z2} Z3={z3}")
        else:
            print("  NO FEASIBLE COMPLETE STATE")
