"""From-empty preference-regret beam constructor.

Genuinely new construction algorithm for the P3-like class: low-Z1 (tardiness
near-solved), strongly Z2/Z3-dominated instances (prob_22, prob_29, prob_14 are the
local witnesses).  Does NOT initialize from, compare against during search, or repair
a v102 incumbent -- it builds a complete solution from an empty state and only
consults the authoritative checker (utils.check_feasibility) to score finished
candidates.

Reuses validated geometry/slot primitives from the existing pipeline (Bay/Block,
bg._find_earliest_slot, bg._block_bbox, M._gen_candidates, M._incr_feasible_insert,
M._insert_block) because those are geometry/checker utilities, not search
trajectory.  The selection policy, scoring, beam management, and backtracking below
are new and do not import or call into _access_graph.py or myalgorithm.py.

Core idea
---------
At each step, instead of a fixed release/EDD/slack ordering, score every REMAINING
block by:
  1. regret  = (objective-marginal-cost of its 2nd-best bay) - (best bay)
               over ALL bays x orientations it can legally occupy right now.
               High regret = placing it "wrong" (or late) is expensive relative to
               placing it right -- decide these blocks first, while options are open.
  2. bay scarcity = 1 / (# bays offering a placement within `pref_gap` of its best
               preference score) -- if only one bay can satisfy its top preference
               and that bay is filling up, its window to get preference-optimal
               placement is closing.
  3. temporal slack = due_date - release_time - processing_time (less slack = more
               urgent, independent of regret; a slack-critical block that also has
               low regret still needs to go before it becomes infeasible).
  4. geometry scarcity = 1 / (# legal (bay, orientation, position) candidates found).

These combine into a priority; the single highest-priority remaining block is chosen
to place next in each beam state (not a fixed batch order -- the choice re-evaluates
every step because scarcity/regret shift as bays fill).

Each chosen block is placed via its top-K distinct-bay options (by projected exact
weighted marginal objective, not raw tardiness), producing up to K children per
parent state.  The beam prunes to distinct BAY-ASSIGNMENT signatures (a hash of
which bay every already-placed block ended up in) so states are not near-duplicates
that only differ by an x/y jitter -- true diversity of partition, not position noise.

Small rollback: if the chosen block's best available option has a preference
penalty higher than what was achievable ROLLBACK_WINDOW steps ago (its preferred bay
was open then and has since filled), the state may roll back its last
ROLLBACK_WINDOW insertions, place the regretful block first (forced into its
preferred bay if any legal slot exists there), then let the remaining rolled-back
blocks re-enter the normal priority queue. Bounded by ROLLBACK_BUDGET rollbacks per
state to avoid thrashing.

Final scoring: only COMPLETE states are scored, via the real weighted objective
through utils.check_feasibility (never Z1-only, never partial/approximate for the
kept result -- partial cost is an internal beam heuristic only). Several
deterministic order/weighting variants are run and the best fully-checked complete
solution across all variants is kept.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
SUB = os.path.join(os.path.dirname(ROOT), "..", "archive/workspaces/submission_v102_router_work")
SUB = os.path.abspath(SUB)
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, Block, check_feasibility  # noqa: E402


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class BeamState:
    __slots__ = ("assignments", "placed", "schedules", "loads", "cost",
                 "remaining", "history", "rollbacks_used", "bay_sig",
                 "busy_until", "pref_deficit_sum", "spatial_sig")

    def __init__(self, n_bays: int, n_blocks: int):
        self.assignments: dict[int, dict] = {}
        self.placed: list[list] = [[] for _ in range(n_bays)]
        self.schedules: list[list] = [[] for _ in range(n_bays)]
        self.loads: list[float] = [0.0] * n_bays
        self.cost = 0.0
        self.remaining = set(range(n_blocks))
        self.history: list[dict] = []       # insertion order, for rollback
        self.rollbacks_used = 0
        self.bay_sig: tuple = ()            # sorted (block_id, bay_id) so far
        # Cheap running state for the approximate-regret ranker (approx_regret_beam.py):
        # per-bay "busy until" envelope and cumulative preference deficit, both O(1)
        # to maintain incrementally instead of re-enumerating candidates.
        self.busy_until: list[float] = [0.0] * n_bays
        self.pref_deficit_sum = 0.0
        # Coarse (block_id, bay_id, x_bucket, y_bucket) signature per placement, used
        # by spatial_beam.py to dedup near-identical placements/states by OCCUPANCY,
        # not just bay assignment. Unused (stays empty) by the EDD/regret paths.
        self.spatial_sig: tuple = ()

    def clone(self) -> "BeamState":
        s = BeamState.__new__(BeamState)
        s.assignments = dict(self.assignments)
        s.placed = [list(x) for x in self.placed]
        s.schedules = [list(x) for x in self.schedules]
        s.loads = list(self.loads)
        s.cost = self.cost
        s.remaining = set(self.remaining)
        s.history = list(self.history)
        s.rollbacks_used = self.rollbacks_used
        s.bay_sig = self.bay_sig
        s.busy_until = list(self.busy_until)
        s.pref_deficit_sum = self.pref_deficit_sum
        s.spatial_sig = self.spatial_sig
        return s


def _z2(loads, bay_weights):
    w = [u * l for u, l in zip(bay_weights, loads)]
    return max(w, default=0.0) - min(w, default=0.0)


def _apply(state: BeamState, prob, a: dict, w1, w2, w3, bay_weights):
    bid = a["block_id"]
    bd = prob["blocks"][bid]
    pref = max(bd["bay_preferences"]) - bd["bay_preferences"][a["bay_id"]]
    tardy = max(0, a["exit"] - bd["due_date"])
    new_loads = list(state.loads)
    new_loads[a["bay_id"]] += bd["workload"]
    state.loads = new_loads
    state.cost += w1 * tardy + w3 * pref
    M._insert_block(a, state.placed, state.schedules, state.loads,
                     prob["blocks"], state.assignments)
    state.remaining.discard(bid)
    state.history.append(a)
    state.bay_sig = state.bay_sig + ((bid, a["bay_id"]),)
    j = a["bay_id"]
    if a["exit"] > state.busy_until[j]:
        state.busy_until[j] = a["exit"]
    state.pref_deficit_sum += pref


def _undo_last(state: BeamState, prob):
    a = state.history.pop()
    bid = a["block_id"]
    j = a["bay_id"]
    bd = prob["blocks"][bid]
    # placed/schedules for bay j: remove the matching entry (appended, so it is
    # not necessarily last in that bay's list once other bays' inserts interleave;
    # search from the tail).
    for i in range(len(state.placed[j]) - 1, -1, -1):
        if state.placed[j][i].block_id == bid:
            del state.placed[j][i]
            del state.schedules[j][i]
            break
    state.loads[j] -= bd["workload"]
    del state.assignments[bid]
    state.remaining.add(bid)
    state.bay_sig = state.bay_sig[:-1]
    if state.spatial_sig:
        state.spatial_sig = state.spatial_sig[:-1]
    # busy_until[j] may have been set by the removed block; recompute from what's
    # left in bay j (cheap -- rollback is rare, bounded by rollback_window/budget).
    state.busy_until[j] = max((e for _a, e in state.schedules[j]), default=0.0)
    # state.cost / pref_deficit_sum are stale after this; caller must recompute
    # (see _recompute_partial_cost / _recompute_pref_deficit).
    return a


# ---------------------------------------------------------------------------
# Candidate placement generation for one block, all bays/orientations
# ---------------------------------------------------------------------------

def _block_options(state: BeamState, prob, bays, bid, bay_weights, w1, w2, w3):
    """Return list of (marginal_cost, assignment) across every legal
    (bay, orientation, position), sorted ascending. Uses the validated
    candidate generator + earliest-slot search (authoritative, no shortcuts)."""
    bd = prob["blocks"][bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    smax = max(bd["bay_preferences"])
    out = []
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
                out.append((cost, a))
    out.sort(key=lambda t: t[0])
    return out


# ---------------------------------------------------------------------------
# Regret / priority for choosing WHICH block to place next
# ---------------------------------------------------------------------------

def _priority(state: BeamState, prob, bays, bid, bay_weights, w1, w2, w3,
              reg_w, slack_w, scar_w, geo_w):
    opts = _block_options(state, prob, bays, bid, bay_weights, w1, w2, w3)
    if not opts:
        # infeasible right now under any bay/orientation -- highest possible
        # priority, must be resolved (rollback candidate) before it gets worse.
        return (1e18, opts)
    best = opts[0][0]
    # second best from a DIFFERENT bay (regret between genuinely different choices,
    # not two positions in the same bay).
    second = None
    for c, a in opts[1:]:
        if a["bay_id"] != opts[0][1]["bay_id"]:
            second = c
            break
    regret = (second - best) if second is not None else 0.0
    bd = prob["blocks"][bid]
    smax = max(bd["bay_preferences"])
    pref_ok_bays = {a["bay_id"] for _c, a in opts
                    if smax - bd["bay_preferences"][a["bay_id"]] == 0}
    scarcity = 1.0 / max(1, len(pref_ok_bays)) if pref_ok_bays else 1.0
    slack = bd["due_date"] - bd["release_time"] - bd["processing_time"]
    geo = 1.0 / max(1, len(opts))
    priority = (reg_w * regret + scar_w * scarcity * 1000.0
                + geo_w * geo * 1000.0 - slack_w * slack)
    return (priority, opts)


def _choose_next(state: BeamState, prob, bays, bay_weights, w1, w2, w3,
                  weights, frontier_pool):
    reg_w, slack_w, scar_w, geo_w = weights
    # cheap pre-filter: only fully evaluate the FRONTIER_POOL most temporally
    # urgent remaining blocks (regret/scarcity are evaluated exactly for those;
    # this bounds cost while still making the choice dynamic every step).
    pool = sorted(
        state.remaining,
        key=lambda b: (prob["blocks"][b]["due_date"],
                       prob["blocks"][b]["due_date"] - prob["blocks"][b]["release_time"]
                       - prob["blocks"][b]["processing_time"], b),
    )[:frontier_pool]
    best_bid, best_pri, best_opts = None, None, None
    for bid in pool:
        pri, opts = _priority(state, prob, bays, bid, bay_weights, w1, w2, w3,
                              reg_w, slack_w, scar_w, geo_w)
        if best_pri is None or pri > best_pri:
            best_bid, best_pri, best_opts = bid, pri, opts
    return best_bid, best_opts


# ---------------------------------------------------------------------------
# Beam search (one deterministic variant)
# ---------------------------------------------------------------------------

def _resolve_stuck(state: BeamState, prob, bays, bid, bay_weights, w1, w2, w3,
                    rollback_window, rollback_budget):
    """No legal placement for `bid` right now. Roll back a bounded window of
    the state's most recent insertions and retry. Returns fresh opts, or None
    if still stuck / rollback budget exhausted."""
    if state.rollbacks_used >= rollback_budget or not state.history:
        return None
    undone = [_undo_last(state, prob)
              for _ in range(min(rollback_window, len(state.history)))]
    state.rollbacks_used += 1
    for a in reversed(undone):
        state.remaining.add(a["block_id"])
    state.cost = _recompute_partial_cost(state, prob)
    state.pref_deficit_sum = _recompute_pref_deficit(state, prob)
    return _block_options(state, prob, bays, bid, bay_weights, w1, w2, w3) or None


def _expand_state(state, prob, bays, bay_weights, w1, w2, w3, weights,
                  frontier_pool, place_branch, rollback_window, rollback_budget,
                  seen_sigs, out):
    if not state.remaining:
        out.append(state)
        return
    bid, opts = _choose_next(state, prob, bays, bay_weights, w1, w2, w3,
                             weights, frontier_pool)
    if bid is None:
        out.append(state)
        return
    if not opts:
        opts = _resolve_stuck(state, prob, bays, bid, bay_weights, w1, w2, w3,
                              rollback_window, rollback_budget)
        if not opts:
            return  # dead branch
    distinct = []
    used_keys = set()
    for cost, a in opts:
        # Diversify by (bay, orientation): with only a handful of bays, capping
        # on bay alone starves orientation diversity even when place_branch > n_bays.
        key = (a["bay_id"], a["orient_idx"])
        if key in used_keys:
            continue
        used_keys.add(key)
        distinct.append((cost, a))
        if len(distinct) >= place_branch:
            break
    for _cost, a in distinct:
        child = state.clone()
        _apply(child, prob, a, w1, w2, w3, bay_weights)
        if child.bay_sig in seen_sigs:
            continue
        seen_sigs.add(child.bay_sig)
        out.append(child)


def construct(prob, bays, bay_weights, w1, w2, w3, *, beam_width=5,
              place_branch=3, frontier_pool=8, rollback_window=4,
              rollback_budget=3, weights=(1.0, 0.02, 1.0, 1.0),
              deadline=None, log=False):
    n_bays = len(bays)
    n_blocks = len(prob["blocks"])
    beam = [BeamState(n_bays, n_blocks)]
    step = 0
    while any(s.remaining for s in beam):
        if deadline is not None and time.monotonic() > deadline:
            break
        step += 1
        children = []
        seen_sigs = set()
        for state in beam:
            _expand_state(state, prob, bays, bay_weights, w1, w2, w3, weights,
                          frontier_pool, place_branch, rollback_window,
                          rollback_budget, seen_sigs, children)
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


def _recompute_partial_cost(state: BeamState, prob):
    total = 0.0
    for bid, a in state.assignments.items():
        bd = prob["blocks"][bid]
        tardy = max(0, a["exit"] - bd["due_date"])
        pref = max(bd["bay_preferences"]) - bd["bay_preferences"][a["bay_id"]]
        total += tardy + pref
    return total


def _recompute_pref_deficit(state: BeamState, prob):
    total = 0.0
    for bid, a in state.assignments.items():
        bd = prob["blocks"][bid]
        total += max(bd["bay_preferences"]) - bd["bay_preferences"][a["bay_id"]]
    return total


# ---------------------------------------------------------------------------
# Full-objective scoring of a complete state via the authoritative checker
# ---------------------------------------------------------------------------

def _solution_from_state(state: BeamState) -> dict:
    ops = M._build_operations(state.assignments)
    return {"operations": ops}


def score_complete(prob, state: BeamState):
    if state.remaining:
        return None
    sol = _solution_from_state(state)
    rc = check_feasibility(prob, sol)
    if not rc["feasible"]:
        return None
    return rc["objective"], rc, sol


# ---------------------------------------------------------------------------
# Multi-variant driver
# ---------------------------------------------------------------------------

VARIANTS = [
    # (beam_width, place_branch, frontier_pool, weights=(reg,slack,scar,geo))
    dict(beam_width=6, place_branch=3, frontier_pool=8, weights=(1.0, 0.02, 1.0, 1.0)),
    dict(beam_width=6, place_branch=3, frontier_pool=8, weights=(2.0, 0.05, 0.5, 0.5)),
    dict(beam_width=4, place_branch=4, frontier_pool=12, weights=(1.0, 0.0, 2.0, 0.5)),
    dict(beam_width=8, place_branch=2, frontier_pool=6, weights=(0.5, 0.1, 1.0, 2.0)),
]


def run(instance_path, budget_s, out_path=None, variants=None, log=True):
    with open(instance_path) as f:
        prob = json.load(f)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    variants = variants or VARIANTS
    started = time.monotonic()
    deadline = started + budget_s
    best = None
    best_obj = None
    best_meta = None
    for vi, cfg in enumerate(variants):
        if time.monotonic() > deadline:
            break
        per_variant_deadline = min(deadline, time.monotonic() + budget_s / len(variants))
        if log:
            print(f"[variant {vi}] {cfg}", file=sys.stderr)
        t0 = time.monotonic()
        M._blk_memo.clear()
        states = construct(prob, bays, bay_weights, w1, w2, w3,
                          beam_width=cfg["beam_width"],
                          place_branch=cfg["place_branch"],
                          frontier_pool=cfg["frontier_pool"],
                          weights=cfg["weights"],
                          deadline=per_variant_deadline, log=log)
        elapsed = time.monotonic() - t0
        n_complete = sum(1 for s in states if not s.remaining)
        if log:
            print(f"  -> {elapsed:.1f}s, {len(states)} beam states, "
                  f"{n_complete} complete", file=sys.stderr)
        for s in states:
            result = score_complete(prob, s)
            if result is None:
                continue
            obj, rc, sol = result
            if log:
                print(f"  candidate obj={obj:.1f} Z1={rc['obj1']:.1f} "
                      f"Z2={rc['obj2']:.1f} Z3={rc['obj3']:.1f}", file=sys.stderr)
            if best_obj is None or obj < best_obj:
                best_obj, best, best_meta = obj, sol, rc
    if out_path and best is not None:
        with open(out_path, "w") as f:
            json.dump(best, f)
    return best, best_obj, best_meta


if __name__ == "__main__":
    inst = sys.argv[1]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    out = sys.argv[3] if len(sys.argv) > 3 else None
    best, obj, meta = run(inst, budget, out)
    if best is None:
        print("NO FEASIBLE SOLUTION FOUND")
        sys.exit(1)
    print(json.dumps({"objective": obj, "obj1": meta["obj1"], "obj2": meta["obj2"],
                      "obj3": meta["obj3"]}, indent=2))
