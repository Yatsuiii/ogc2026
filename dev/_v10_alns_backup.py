"""
OGC 2026 submission.

Entry: algorithm(prob_info, timelimit) -> {"operations": [...]}.

Pipeline:
  1. Baseline EDD greedy -- a feasible solution as the floor.
  2. Incremental-checked reinsertion engine (the improvement loop): tardiness-first
     single-block reinsertion, 2-block make-room moves for crane-blocked tardy
     blocks, and a Z2/Z3 bay-rebalance pass. Every move is gated by an incremental
     feasibility check over only the temporally-overlapping same-bay blocks, so the
     engine runs thousands of moves without a full re-validation. Regime is chosen
     per-instance (see _reinsertion_engine). The best TRUE-objective state seen is
     snapshotted (see _BestSeen) and returned, not the last mutated state.
  3. Full-feasibility gate: adopt the engine result only if it is feasible and
     strictly beats the baseline objective.

A SIGALRM hard deadline plus a trivial feasible fallback guarantee we always return
a feasible solution, never worse than the baseline. Behavior knobs are env-gated
(OGC_SWEEP_BREAK / OGC_REBAL_INLOOP / OGC_BAY2_RULE / OGC_BEST_SEEN); the defaults
are the shipped config.
"""
from __future__ import annotations

import copy
import math
import os
import random
import re
import signal
import time
from contextlib import redirect_stdout
from io import StringIO

import baseline_greedy as bg
from utils import Bay, Block, check_entry, check_exit, check_collisions, check_feasibility

# The pre-Jun-12 baseline, shipped alongside as _legacy_greedy.py. It reaches a
# different Phase-1 basin than the current baseline (old slot semantics + old
# placement) that is better on a handful of small instances (prob_5/6/12). Used
# only as a full-check-gated Phase-4 restart candidate, never the primary path.
# Optional: if the grader strips extra files, the import fails and Phase 4
# simply skips this candidate -- v6 degrades to the conservative-start behavior
# rather than crashing.
try:
    import _legacy_greedy as _legacy
except Exception:   # noqa: BLE001 -- any import failure => skip the candidate
    _legacy = None

# --- experiment gates (default = shipped behavior; flipped only for A/B benches) ---
# OGC_SWEEP_BREAK=1 (default): reinsertion sweep breaks at the first zero-contribution
#   block (fast, tardy-focused). =0: full sweep over all blocks (relocates well-placed
#   blocks too, helping Z2 on bay-imbalance-heavy instances).
# OGC_REBAL_INLOOP=1: run the Z2/Z3 bay-rebalance pass every outer iteration instead
#   of only once at the end.
# OGC_TWO_PHASE=1 (default): run BOTH regimes in sequence (break=True to crush Z1,
#   then break=False on leftover time to recover Z2). Resolves the break tradeoff.
#   =0 collapses to a single regime governed by OGC_SWEEP_BREAK (for A/B isolation).
# OGC_BAY2_RULE=1 (default): for n_bays<=2, force a single full sweep (break=False,
#   no in-loop rebalance) -- rebalance is structurally weak with <=2 bays, and the
#   full sweep's breadth is what cracks prob_1. =0 disables the special case.
_SWEEP_BREAK   = os.environ.get("OGC_SWEEP_BREAK", "1") == "1"
_REBAL_INLOOP  = os.environ.get("OGC_REBAL_INLOOP", "1") == "1"
_TWO_PHASE     = os.environ.get("OGC_TWO_PHASE", "0") == "1"
_BAY2_RULE     = os.environ.get("OGC_BAY2_RULE", "1") == "1"
# OGC_BEST_SEEN=1 (default): return the best TRUE-obj state snapshotted across engine
#   phase boundaries (immune to rebalance wandering the last state up). =0: return the
#   last mutated state (old behavior, no snapshot overhead) -- for A/B isolation.
_BEST_SEEN     = os.environ.get("OGC_BEST_SEEN", "1") == "1"
# OGC_GUROBI=1 (default): run a conflict-minimizing bay-assignment MIP (Gurobi)
#   between the baseline and the reinsertion engine. Gives the engine a structurally
#   better starting point by spreading crane-contention across bays. =0: skip (fall
#   back to pure reinsertion engine on the baseline assignment).
#   SERVER A/B SETTLED THIS (2026-06-18): v8 (ON) vs v9 (OFF) on the hidden set were
#   identical on P1-P5 and Gurobi was -8.6% on P6 (53.28M vs 57.84M) -- net positive,
#   never harmful, so the default is back ON. Note Gurobi only runs on the grading
#   server (full license); our local size-limited license skips it, so local numbers
#   remain a Gurobi-free lower bound on server performance.
# OGC_GUROBI_T=10: wall-clock seconds budgeted for the Gurobi MIP solve.
# OGC_GUROBI_PAIRS=2000: max overlap pairs fed to the MIP. Only the top-K by
#   severity are kept; low-severity pairs barely affect the objective and their
#   linearization constraints (K * n_bays) dominate model-build time.
_GUROBI        = os.environ.get("OGC_GUROBI", "1") == "1"
_GUROBI_T      = float(os.environ.get("OGC_GUROBI_T", "10"))
_GUROBI_PAIRS  = int(os.environ.get("OGC_GUROBI_PAIRS", "2000"))
# OGC_RESTARTS=1 (default): after the engine converges with budget left, repeatedly
#   shake the best solution (ruin-and-recreate a tardy-biased subset of blocks) and
#   rerun the engine from the perturbed state, keeping the best full-check result.
#   Escapes the Phase-1 starting basin on instances where the engine converges early
#   (prob_2/3/8 idle 20-100s of a 180s budget). =0: return after the first engine run.
_RESTARTS      = os.environ.get("OGC_RESTARTS", "1") == "1"
# OGC_FAST_PLACE=1 (default): during Phase 1, cap the baseline's candidate-position
#   generator to the _FAST_K bottom-left x/y values once a bay is crowded. The
#   baseline evaluates the full O(P^2) cross-product of placed-block edges per new
#   block, each with an O(P) slot search -- ~O(P^3), which on dense set-2 instances
#   (150-250 blocks) runs 170s+ and blows the budget into the trivial fallback
#   (obj ~1e9). The cap keeps the bottom-left region good placements live in, so
#   quality barely moves while placement drops to seconds, leaving the engine real
#   time. =0: use the baseline's full candidate set (original, slow on dense).
_FAST_PLACE    = os.environ.get("OGC_FAST_PLACE", "1") == "1"
_FAST_K        = int(os.environ.get("OGC_FAST_K", "12"))
_FAST_MIN      = int(os.environ.get("OGC_FAST_MIN", "15"))
# Active cap for the current Phase-1 build; set per-instance by _run_baseline
# (scaled down by block count). Module-global so _fast_candidate_positions can
# read it without threading it through bg's call signature.
_FAST_K_ACTIVE = _FAST_K
# OGC_ENTRY_CAP=1 (default): time-aware cap on the baseline slot search's candidate
#   ENTRY times. Profiling a 250-block build showed check_entry (Shapely crane-path
#   geometry) is 83% of construction -- it runs once per candidate entry time, ~28
#   per search, and most are crane-blocked. Construction runs UNCAPPED (identical to
#   the baseline, best placement) until _ENTRY_RESERVE seconds before the deadline,
#   then tries only the _ENTRY_TIGHT earliest entries so a huge instance finishes
#   placement in time instead of overrunning into the trivial fallback (obj ~1e9).
#   Capping to early entries also lowers tardiness (earlier exit). When the budget is
#   ample, construction finishes before the deadline and nothing is capped -> zero
#   regression; only budgets too short for full construction ever cap. =0: off.
_ENTRY_CAP_ON  = os.environ.get("OGC_ENTRY_CAP", "1") == "1"
_ENTRY_RESERVE = float(os.environ.get("OGC_ENTRY_RESERVE", "50"))
_ENTRY_TIGHT   = int(os.environ.get("OGC_ENTRY_TIGHT", "4"))
# Monotonic time past which the tight entry cap applies; set per-build by
# _run_baseline, read by _entry_capped_slot. None disables capping for this build.
_CONSTRUCT_DEADLINE = None
# OGC_PLATEAU=1 (default): stop an engine regime once its outer iterations stop
#   producing meaningful gains (relative improvement < _PLATEAU_EPS for
#   _PLATEAU_PATIENCE consecutive iterations), instead of grinding micro-moves to
#   the deadline. Frees the wasted tail budget for Phase-4 diversification, which
#   reaches a better basin on instances the relaxed engine plateaus in (prob_6
#   sits at 138699 from <180s but spun to 357s; legacy start hits 122913). Large
#   per-iteration jumps (prob_1: 267k->39k) never trip it, so full-budget grinders
#   keep the whole budget. =0: grind every regime to the deadline (old behavior).
_PLATEAU        = os.environ.get("OGC_PLATEAU", "1") == "1"
_PLATEAU_EPS    = float(os.environ.get("OGC_PLATEAU_EPS", "1e-3"))
_PLATEAU_PATIENCE = int(os.environ.get("OGC_PLATEAU_PATIENCE", "1"))
# OGC_ITER_SLICE=0.3 (default): cap each engine outer iteration to this fraction of
#   the regime's budget so a single iteration can't grind the whole deadline. This
#   gives the plateau detector the granularity to fire EARLY on instances that hit
#   their basin floor in the first slice (prob_6 reaches 138699 in ~90s then spins),
#   freeing the tail for Phase 4 -- while instances that keep improving every slice
#   (prob_1, the big wins) simply run every slice and keep the whole budget. Only
#   active when _PLATEAU is on. =1.0 disables slicing (one iteration can use it all).
_ITER_SLICE     = float(os.environ.get("OGC_ITER_SLICE", "0.3"))
# OGC_ALNS=1 (default): replace Phase-4 shake iterations with Adaptive Large
#   Neighbourhood Search -- destroy 30% of blocks (tardy-biased) then reinsert using
#   regret-2: always inserts the block whose 2nd-best bay is farthest from its best
#   (most constrained first). Many fast iterations instead of few full-engine restarts.
#   A final engine polish runs on the ALNS best with whatever time remains.
# OGC_ALNS_K_FRAC=0.3: fraction of blocks to destroy per iteration.
_ALNS          = os.environ.get("OGC_ALNS", "1") == "1"
_ALNS_K_FRAC   = float(os.environ.get("OGC_ALNS_K_FRAC", "0.3"))
# OGC_SA=1 (default): after the greedy engine phases, run a simulated-annealing pass
#   that accepts uphill reinsertion moves with probability exp(-delta/T), T decaying
#   from OGC_SA_T0 to near-zero over the remaining budget. This escapes local optima
#   that the greedy passes (and LNS) cannot reach. =0: skip the SA phase.
# OGC_SA_T0=20000: initial temperature, roughly the objective-unit cost of a tardiness
#   move you're willing to accept at the start (1 unit tardiness = w1 ~ 13333 obj units).
# OGC_SA_ALPHA=0.01: cooling ratio; final T = T0 * alpha (near-greedy by end of budget).
# OGC_SA_FRAC=0.4: fraction of remaining post-greedy budget allocated to SA. The rest
#   is left for Phase-4 restarts (which explore different starting basins). SA runs
#   INSIDE the engine budget; restarts run AFTER, so they must share the same deadline.
_SA            = os.environ.get("OGC_SA", "0") == "1"
_SA_T0         = float(os.environ.get("OGC_SA_T0", "50000"))
_SA_ALPHA      = float(os.environ.get("OGC_SA_ALPHA", "0.01"))
_SA_FRAC       = float(os.environ.get("OGC_SA_FRAC", "0.4"))
# OGC_LNS=1 (default): on engine convergence, kick the K most-tardy blocks out and
#   reinsert them in EDD order, giving them a fresh look at the changed landscape.
#   Accept if strictly better; revert otherwise. Fires each time the engine re-plateaus
#   after a successful kick, so one kick can unlock a chain of improvements. =0: disable.
# OGC_LNS_K=8: blocks to remove per kick (top K by w1*tardiness, reinserted EDD).
# OGC_LNS_MIN=20: skip kick if fewer than this many seconds remain (not worth it).
_LNS           = os.environ.get("OGC_LNS", "1") == "1"
_LNS_K         = int(os.environ.get("OGC_LNS_K", "8"))
_LNS_MIN       = float(os.environ.get("OGC_LNS_MIN", "20"))


class _Timeout(BaseException):
    """Raised by the SIGALRM handler when the hard wall-clock deadline is hit.

    Inherits from BaseException (not Exception) so that broad `except Exception`
    clauses in library code -- notably the `except Exception: continue` around
    shapely intersections inside utils.check_entry/check_exit, which baseline's
    Phase-1 placement calls constantly -- cannot swallow it. This lets the alarm
    actually interrupt baseline's un-guarded placement loop.
    """
    pass


def _alarm_handler(signum, frame):
    raise _Timeout()


# Bay-weight factor: heavier (smaller) bays count workload more in the Z2 imbalance.
def _bay_weights(bays_data: list[dict]) -> list[float]:
    avg_area = sum(d["width"] * d["height"] for d in bays_data) / len(bays_data)
    return [avg_area / (d["width"] * d["height"]) for d in bays_data]


# ---------------------------------------------------------------------------
# State parsing & construction
# ---------------------------------------------------------------------------

def _parse_solution(prob_info: dict, solution: dict):
    """Reconstruct per-bay state from a solution dict."""
    bays_data   = prob_info["bays"]
    blocks_data = prob_info["blocks"]
    n_bays      = len(bays_data)

    assignments  = {}
    bay_placed   = [[] for _ in range(n_bays)]
    bay_schedule = [[] for _ in range(n_bays)]
    bay_loads    = [0.0] * n_bays

    block_info = {}
    for date_str, ops in solution["operations"].items():
        for op in ops:
            bid = op["block_id"]
            if op["type"] == "ENTRY":
                block_info.setdefault(bid, {}).update({
                    "bay_id":     op["bay_id"],
                    "x":          op["x"],
                    "y":          op["y"],
                    "orient_idx": op["orient_idx"],
                    "entry":      int(date_str),
                })
            elif op["type"] == "EXIT":
                block_info.setdefault(bid, {}).update({"exit": int(date_str)})

    for bid, info in block_info.items():
        j      = info["bay_id"]
        blk    = Block(bid, blocks_data[bid], info["x"], info["y"], info["orient_idx"])
        entry  = info["entry"]
        exit_t = info["exit"]
        bay_placed[j].append(blk)
        bay_schedule[j].append((entry, exit_t))
        bay_loads[j] += blocks_data[bid]["workload"]
        assignments[bid] = {
            "block_id":   bid,
            "bay_id":     j,
            "x":          info["x"],
            "y":          info["y"],
            "orient_idx": info["orient_idx"],
            "entry":      entry,
            "exit":       exit_t,
        }

    return assignments, bay_placed, bay_schedule, bay_loads


def _build_operations(assignments: dict) -> dict:
    """
    Build the "operations" dict from assignments.

    CRITICAL: at each time-point, EXIT operations must precede ENTRY operations
    (check_feasibility Stage 5 rejects any EXIT listed after an ENTRY at the same
    time). We sort each bucket by (0=EXIT/1=ENTRY, block_id) -- matching the
    organizer baseline's encoding. Without this, a block exiting as another
    enters at the same time-point produces a spurious Stage-5 infeasibility.
    """
    buckets: dict[int, list[tuple]] = {}
    for a in assignments.values():
        buckets.setdefault(int(a["exit"]), []).append(
            (0, a["block_id"], "EXIT", a))
        buckets.setdefault(int(a["entry"]), []).append(
            (1, a["block_id"], "ENTRY", a))
    operations: dict[str, list[dict]] = {}
    for t in sorted(buckets):
        result = []
        for _, _, kind, a in sorted(buckets[t], key=lambda r: (r[0], r[1])):
            if kind == "ENTRY":
                result.append({
                    "type": "ENTRY", "block_id": a["block_id"],
                    "bay_id": a["bay_id"], "x": a["x"], "y": a["y"],
                    "orient_idx": a["orient_idx"],
                })
            else:
                result.append({
                    "type": "EXIT", "block_id": a["block_id"],
                    "bay_id": a["bay_id"],
                })
        operations[str(t)] = result
    return operations


# ---------------------------------------------------------------------------
# Approximate objective (fast, matches check_feasibility within rounding)
# ---------------------------------------------------------------------------

def _compute_objective_approx(prob_info: dict, assignments: dict,
                              bay_loads: list[float],
                              bay_weights: list[float]) -> float:
    blocks_data = prob_info["blocks"]
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]
    n_bays = len(bay_loads)

    z1 = 0.0
    z3 = 0.0
    for a in assignments.values():
        bd = blocks_data[a["block_id"]]
        z1 += max(0, a["exit"] - bd["due_date"])
        z3 += max(bd["bay_preferences"]) - bd["bay_preferences"][a["bay_id"]]

    z2 = 0.0
    for j1 in range(n_bays):
        for j2 in range(j1 + 1, n_bays):
            diff = abs(bay_weights[j1] * bay_loads[j1] - bay_weights[j2] * bay_loads[j2])
            if diff > z2:
                z2 = diff
    return w1 * z1 + w2 * math.floor(z2) + w3 * z3


# ---------------------------------------------------------------------------
# Placement search (delegates to baseline kernel)
# ---------------------------------------------------------------------------

_MAX_CANDIDATES_PER_ORIENT = 16


def _aabb_overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _rank_and_cap_candidates(candidates: list[tuple[int, int]],
                             bb: tuple, placed_aabbs: list[tuple],
                             cap: int) -> list[tuple[int, int]]:
    """
    Cap candidate (x, y) list to top-`cap` ranked by:
      1. AABB-overlap count with existing blocks (fewer = easier to fit in time)
      2. top-y (lower = tighter packing)
      3. x (leftmost first)
    """
    if len(candidates) <= cap:
        return candidates
    ranked = []
    lx, ly, hx, hy = bb
    for (px, py) in candidates:
        new_aabb = (px + lx, py + ly, px + hx, py + hy)
        overlap = sum(1 for ab in placed_aabbs if _aabb_overlap(new_aabb, ab))
        ranked.append((overlap, py + hy, px, px, py))
    ranked.sort()
    return [(r[3], r[4]) for r in ranked[:cap]]


def _try_place_block(bid: int, prob_info: dict, bays: list[Bay],
                     bay_placed: list[list[Block]],
                     bay_schedule: list[list[tuple]],
                     bay_loads: list[float],
                     bay_weights: list[float],
                     w1: float, w2: float, w3: float,
                     restrict_bay: int | None = None,
                     return_score: bool = False):
    """Search (bay, orient, pos) for block bid -> best-scored assignment, or None.

    restrict_bay: if set, only consider that bay (used by Gurobi soft-hint).
    return_score: also return the placement score for the caller's comparisons.
    """
    blocks_data = prob_info["blocks"]
    blk_data    = blocks_data[bid]
    r_time      = blk_data["release_time"]
    proc        = blk_data["processing_time"]
    due         = blk_data["due_date"]
    workload    = blk_data["workload"]
    prefs       = blk_data["bay_preferences"]
    s_max       = max(prefs)

    bay_indices = [restrict_bay] if restrict_bay is not None else range(len(bays))
    best_score  = float("inf")
    best_assign = None

    for j in bay_indices:
        bay = bays[j]
        pref_penalty   = s_max - prefs[j]
        placed_aabbs_j = [b.bounding_rect() for b in bay_placed[j]]
        for oi in range(len(blk_data["shape"])):
            bb = bg._block_bbox(blk_data, oi)
            bw, bh = bb[2] - bb[0], bb[3] - bb[1]
            if bw > bay.width + 1e-6 or bh > bay.height + 1e-6:
                continue

            candidates = bg._candidate_positions(
                bay.width, bay.height, bay_placed[j], bb)
            candidates = _rank_and_cap_candidates(
                candidates, bb, placed_aabbs_j, _MAX_CANDIDATES_PER_ORIENT)

            for (px, py) in candidates:
                new_blk = Block(bid, blk_data, px, py, oi)
                if not bay.contains_block(new_blk):
                    continue

                entry, exit_t = bg._find_earliest_slot(
                    new_blk, bay, bay_placed[j], bay_schedule[j], r_time, proc)
                if entry is None:
                    continue

                tardiness = max(0, exit_t - due)
                top_y     = new_blk.bounding_rect()[3]
                score     = bg._placement_score(
                    tardiness, workload, bay_loads, j,
                    pref_penalty, bay_weights, w1, w2, w3, top_y)

                if score < best_score:
                    best_score = score
                    best_assign = {
                        "block_id":   bid,
                        "bay_id":     j,
                        "x":          px,
                        "y":          py,
                        "orient_idx": oi,
                        "entry":      entry,
                        "exit":       exit_t,
                    }

    if return_score:
        return best_assign, best_score
    return best_assign


def _force_place_assign(bid: int, prob_info: dict, bays: list[Bay],
                        bay_schedule: list[list[tuple]]) -> dict:
    """Empty-bay fallback placement -- always returns an assignment."""
    blocks_data = prob_info["blocks"]
    blk_data    = blocks_data[bid]
    prefs       = blk_data["bay_preferences"]
    bay_id, px, py, oi, entry, exit_t = bg._force_place(
        bid, blocks_data, bays, bay_schedule, prefs)
    return {
        "block_id":   bid,
        "bay_id":     bay_id,
        "x":          px,
        "y":          py,
        "orient_idx": oi,
        "entry":      entry,
        "exit":       exit_t,
    }


# ---------------------------------------------------------------------------
# State mutation
# ---------------------------------------------------------------------------

def _remove_block(bid: int, assignments: dict,
                  bay_placed: list[list[Block]],
                  bay_schedule: list[list[tuple]],
                  bay_loads: list[float],
                  blocks_data: list[dict]) -> dict:
    old = assignments.pop(bid)
    j   = old["bay_id"]
    idx = next(k for k, b in enumerate(bay_placed[j]) if b.block_id == bid)
    bay_placed[j].pop(idx)
    bay_schedule[j].pop(idx)
    bay_loads[j] -= blocks_data[bid]["workload"]
    return old


def _insert_block(a: dict,
                  bay_placed: list[list[Block]],
                  bay_schedule: list[list[tuple]],
                  bay_loads: list[float],
                  blocks_data: list[dict],
                  assignments: dict):
    bid = a["block_id"]
    j   = a["bay_id"]
    blk = Block(bid, blocks_data[bid], a["x"], a["y"], a["orient_idx"])
    bay_placed[j].append(blk)
    bay_schedule[j].append((a["entry"], a["exit"]))
    bay_loads[j] += blocks_data[bid]["workload"]
    assignments[bid] = a


# ---------------------------------------------------------------------------
# Incremental single-block feasibility checker (validated in dev/incr_validate.py)
# 39-68x faster than full check_feasibility; proven 0 false-feasibles across 880 moves.
# ---------------------------------------------------------------------------

def _blk(prob_info: dict, bid: int, a: dict) -> Block:
    return Block(block_id=bid, block_data=prob_info["blocks"][bid],
                 x=int(round(a["x"])), y=int(round(a["y"])),
                 orient_idx=a["orient_idx"])


def _incr_feasible_insert(prob_info: dict, bays: list[Bay],  # noqa: C901 - validated hot-path checker, branchy by nature
                           assignments: dict, Xbid: int, Xa: dict) -> bool:
    """
    Check whether inserting block Xbid with assignment Xa into the current state
    (assignments must NOT contain Xbid) keeps the full solution feasible.

    Conservative superset of Stage-5 checks — never false-feasible.
    Validated 0 false-feasibles / 0 false-infeasibles vs check_feasibility.
    """
    bd = prob_info["blocks"][Xbid]
    eX, xX, jX = Xa["entry"], Xa["exit"], Xa["bay_id"]
    # Stage 1 local checks
    if eX < bd["release_time"] - 1e-6: return False
    if xX - eX < bd["processing_time"] - 1e-6: return False
    if not (0 <= jX < len(bays)): return False
    if not (0 <= Xa["orient_idx"] < len(bd["shape"])): return False

    bay = bays[jX]
    X = _blk(prob_info, Xbid, Xa)
    if not bay.contains_block(X):
        return False

    same_bay = [(bid, a) for bid, a in assignments.items() if a["bay_id"] == jX]

    # X's own ENTRY: blocks present at eX
    present_entry = [_blk(prob_info, bid, a) for bid, a in same_bay
                     if a["entry"] <= eX and a["exit"] > eX]
    if check_entry(bay, present_entry, X, fast=True):
        return False

    # X's own EXIT: blocks present at xX (conservative: inclusive of exit_Y == xX)
    present_exit = [_blk(prob_info, bid, a) for bid, a in same_bay
                    if a["entry"] < xX and a["exit"] >= xX]
    if check_exit(bay, present_exit, X, fast=True):
        return False

    for bid, a in same_bay:
        eY, xY = a["entry"], a["exit"]
        Y = _blk(prob_info, bid, a)
        # Spatial collision during overlap
        if eY < xX and eX < xY:
            if check_collisions(bay, [X, Y]):
                return False
        # X obstructs Y's entry
        if eX <= eY < xX:
            if check_entry(bay, [X], Y, fast=True):
                return False
        # Same-time entry: Y must not obstruct X either
        if eY == eX:
            if check_entry(bay, [Y], X, fast=True):
                return False
        # X obstructs Y's exit
        if eX < xY <= xX:
            if check_exit(bay, [X], Y, fast=True):
                return False
    return True


# ---------------------------------------------------------------------------
# Feasibility repair (rescue an infeasible baseline)
# ---------------------------------------------------------------------------

def _repair_to_feasible(prob_info: dict, bays: list[Bay],
                        blocks_data: list[dict], bay_weights: list[float],
                        w1: float, w2: float, w3: float,
                        assignments: dict, bay_placed: list, bay_schedule: list,
                        bay_loads: list, deadline: float,
                        max_iters: int = 60) -> bool:
    """
    Iteratively repair an infeasible solution to feasibility.

    check_feasibility returns violations naming the offending block_ids. We
    remove those blocks and re-place them with _try_place_block (which always
    returns an in-bounds, crane-feasible-at-entry placement) or _force_place_assign
    as a fallback. Re-checking each round advances through the stages until
    feasible. Converges in a few iterations when only a handful of blocks are bad
    (e.g. prob_20: baseline leaves 2 out-of-bounds blocks -> feasible in ~4 iters).

    Returns True iff a feasible solution was reached (state mutated in place).
    """
    # A block that keeps re-appearing as a violator is in a crane-path cycle:
    # _try_place_block keeps handing it the same locally-feasible slot, which a
    # neighbour then invalidates, so the repair oscillates and never converges
    # (dense set-2 instances at short budgets). Once a block has violated twice we
    # park it in a guaranteed-feasible empty-bay window (_force_place_assign),
    # which breaks the cycle: an empty-bay placement is crane-clear at its own
    # entry/exit and, being scheduled when the bay is otherwise empty, blocks no
    # one else -- so it never re-violates. The parked block's tardiness is then
    # pulled back down by the engine. Mirrors the baseline's own forced_ids logic.
    seen: dict[int, int] = {}
    for _ in range(max_iters):
        if time.monotonic() >= deadline:
            return False
        cand = {"operations": _build_operations(assignments)}
        r = check_feasibility(prob_info, cand)
        if r["feasible"]:
            return True
        bad = set()
        for v in r["violations"]:
            bad.update(int(m) for m in re.findall(r"block (\d+)", v))
        if not bad:
            return False  # violation we can't attribute to a block
        for bid in bad:
            if bid not in assignments or time.monotonic() >= deadline:
                continue
            seen[bid] = seen.get(bid, 0) + 1
            _remove_block(bid, assignments, bay_placed, bay_schedule,
                          bay_loads, blocks_data)
            new = None
            if seen[bid] < 2:
                new = _try_place_block(bid, prob_info, bays, bay_placed,
                                       bay_schedule, bay_loads, bay_weights,
                                       w1, w2, w3)
            if new is None:  # recurring violator, or no feasible slot -> park it
                new = _force_place_assign(bid, prob_info, bays, bay_schedule)
            _insert_block(new, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
    cand = {"operations": _build_operations(assignments)}
    return check_feasibility(prob_info, cand)["feasible"]


# ---------------------------------------------------------------------------
# Reinsertion engine (the core improvement loop)
# ---------------------------------------------------------------------------

def _reinsertion_sweep(prob_info: dict, bays: list[Bay],
                       blocks_data: list[dict], bay_weights: list[float],
                       w1: float, w2: float, w3: float,
                       assignments: dict,
                       bay_placed: list, bay_schedule: list, bay_loads: list,
                       best_obj: float, deadline: float,
                       sweep_break: bool = True) -> tuple[float, int]:
    """
    Repeated tardiness-first single-block re-placement until no improvement or
    deadline. Returns (best_obj, n_accepted).

    Blocks are processed in descending order of their self-contribution to the
    objective (w1*tardiness + w3*pref_penalty). With sweep_break=True, once that
    contribution hits zero we BREAK -- the remaining blocks can only be improved
    via Z2 (workload balance), so we skip wasting expensive _try_place_block calls
    on ~80% of well-placed blocks, letting the engine do far more passes over the
    tardy blocks. This is the right regime for big/tardy-dominated instances. With
    sweep_break=False we keep going (full sweep) -- the broader move set relocates
    well-placed blocks for Z2 and escapes local optima on smaller/Z2-sensitive
    instances (see ogc2026-break-regime-tradeoff). The two-phase engine runs both.
    """
    total_acc = 0
    for _pass in range(200):
        if time.monotonic() >= deadline:
            break
        prio = sorted(
            assignments.items(),
            key=lambda kv: -(w1 * max(0, kv[1]["exit"] - blocks_data[kv[0]]["due_date"])
                             + w3 * (max(blocks_data[kv[0]]["bay_preferences"])
                                     - blocks_data[kv[0]]["bay_preferences"][kv[1]["bay_id"]])))
        round_acc = 0
        for bid, a in prio:
            if time.monotonic() >= deadline:
                break
            contrib = (w1 * max(0, a["exit"] - blocks_data[bid]["due_date"])
                       + w3 * (max(blocks_data[bid]["bay_preferences"])
                               - blocks_data[bid]["bay_preferences"][a["bay_id"]]))
            if contrib <= 1e-9 and sweep_break:
                break  # rest are all zero-contribution; leave Z2 to rebalance
            old = _remove_block(bid, assignments, bay_placed, bay_schedule,
                                 bay_loads, blocks_data)
            new = _try_place_block(bid, prob_info, bays, bay_placed,
                                   bay_schedule, bay_loads, bay_weights,
                                   w1, w2, w3)
            if new is None or not _incr_feasible_insert(prob_info, bays,
                                                         assignments, bid, new):
                _insert_block(old, bay_placed, bay_schedule, bay_loads,
                              blocks_data, assignments)
                continue
            _insert_block(new, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            newobj = _compute_objective_approx(prob_info, assignments,
                                               bay_loads, bay_weights)
            if newobj < best_obj - 1e-6:
                best_obj = newobj
                round_acc += 1
            else:
                _remove_block(bid, assignments, bay_placed, bay_schedule,
                               bay_loads, blocks_data)
                _insert_block(old, bay_placed, bay_schedule, bay_loads,
                               blocks_data, assignments)
        total_acc += round_acc
        if round_acc == 0:
            break
    return best_obj, total_acc


class _BestSeen:
    """Tracks the best TRUE-objective state seen across engine phase boundaries.

    The engine mutates `assignments` in place and steers by an APPROX objective
    (`_compute_objective_approx`, which floors Z2), so a bay-rebalance move can
    lower the approx objective while raising the true `check_feasibility` score.
    Returning the *last* mutated state therefore can be worse than an earlier one
    (observed on prob_14/18/20). This snapshots `assignments` at the true minimum
    and lets the engine return that snapshot instead of its final state. It can
    never make any instance worse: it is seeded with the (feasible) baseline and
    only ever replaces it on a strict true-objective improvement.

    Cost: one `check_feasibility` per `offer` (~22ms on the 300-block instance),
    called only at phase boundaries (tens of times, not per move).
    """
    __slots__ = ("prob", "assign", "true_obj")

    def __init__(self, prob_info: dict, assignments: dict, true_obj: float):
        self.prob = prob_info
        self.assign = copy.deepcopy(assignments)
        self.true_obj = true_obj

    def offer(self, assignments: dict) -> None:
        """Score the current state with the full checker; keep it if strictly better."""
        sol = {"operations": _build_operations(assignments)}
        try:
            with redirect_stdout(StringIO()):
                r = check_feasibility(self.prob, sol)
        except Exception:
            return
        if r.get("feasible") and r["objective"] < self.true_obj - 1e-6:
            self.true_obj = r["objective"]
            self.assign = copy.deepcopy(assignments)


def _sa_phase(prob_info: dict, bays: list[Bay],
              blocks_data: list[dict], bay_weights: list[float],
              w1: float, w2: float, w3: float,
              assignments: dict,
              bay_placed: list, bay_schedule: list, bay_loads: list,
              best_obj: float, deadline: float) -> float:
    """Simulated-annealing improvement pass. Runs after the greedy engine plateaus.

    Picks a random block each iteration and tries its best placement. Accepts the
    move if it improves the objective; otherwise accepts with probability exp(-delta/T).
    T decays exponentially from _SA_T0 to _SA_T0*_SA_ALPHA over the remaining budget,
    so the search starts exploratory and ends greedy. Tracks the best-ever assignments
    (shallow copy: inner dicts are immutable once created) and restores them at the end.
    Bay structures are left inconsistent after restore -- callers must not use them after
    this phase (they build the final solution from assignments only).
    """
    if not _SA or time.monotonic() >= deadline:
        return best_obj

    t_start  = time.monotonic()
    t_total  = max(deadline - t_start, 1.0)
    log_cool = math.log(_SA_ALPHA)  # log ratio for fast T computation

    best_assign  = {k: dict(v) for k, v in assignments.items()}
    best_ever    = best_obj
    cur_obj      = best_obj
    block_ids    = list(assignments.keys())

    for _it in range(10_000_000):
        now = time.monotonic()
        if now >= deadline:
            break
        elapsed = now - t_start
        T = _SA_T0 * math.exp(log_cool * elapsed / t_total)

        bid = random.choice(block_ids)
        old = _remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
        new = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                               bay_loads, bay_weights, w1, w2, w3)
        if new is None or not _incr_feasible_insert(prob_info, bays, assignments, bid, new):
            _insert_block(old, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)
            continue
        _insert_block(new, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)
        new_obj = _compute_objective_approx(prob_info, assignments, bay_loads, bay_weights)

        delta = new_obj - cur_obj
        accept = delta < 0 or (T > 1e-9 and random.random() < math.exp(-delta / T))
        if accept:
            cur_obj = new_obj
            if new_obj < best_ever - 1e-6:
                best_ever = new_obj
                best_assign = {k: dict(v) for k, v in assignments.items()}
        else:
            _remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
            _insert_block(old, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)

    if best_ever < best_obj - 1e-6:
        assignments.clear()
        assignments.update(best_assign)
    return best_ever


def _lns_kick(prob_info: dict, bays: list[Bay],
              blocks_data: list[dict], bay_weights: list[float],
              w1: float, w2: float, w3: float,
              assignments: dict,
              bay_placed: list, bay_schedule: list, bay_loads: list,
              best_obj: float) -> float:
    """Remove the K most-tardy blocks and reinsert in EDD order.

    If the resulting objective is strictly better than best_obj, keeps the new
    state and returns the new objective. Otherwise reverts all mutations and
    returns best_obj unchanged. Never makes the solution infeasible: removed
    blocks always get a slot via _force_place_assign as a fallback.
    """
    tardy = sorted(
        assignments.items(),
        key=lambda kv: -(w1 * max(0.0, kv[1]["exit"] - blocks_data[kv[0]]["due_date"])),
    )
    to_kick = [bid for bid, _ in tardy[:_LNS_K]
               if w1 * max(0.0, tardy[0][1]["exit"] - blocks_data[tardy[0][0]]["due_date"]) > 0]
    if not to_kick:
        return best_obj

    # snapshot for rollback (inner lists shallow-copied; Block objects are immutable)
    saved_assign = {kk: dict(v) for kk, v in assignments.items()}
    saved_placed = [list(bp) for bp in bay_placed]
    saved_sched  = [list(bs) for bs in bay_schedule]
    saved_loads  = list(bay_loads)

    for bid in to_kick:
        _remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)

    edd_order = sorted(to_kick, key=lambda b: blocks_data[b]["due_date"])
    for bid in edd_order:
        new = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                               bay_loads, bay_weights, w1, w2, w3)
        if new is None or not _incr_feasible_insert(prob_info, bays, assignments, bid, new):
            new = _force_place_assign(bid, prob_info, bays, bay_schedule)
        _insert_block(new, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)

    new_obj = _compute_objective_approx(prob_info, assignments, bay_loads, bay_weights)
    if new_obj < best_obj - 1e-6:
        return new_obj

    # revert all in-place mutations
    assignments.clear()
    assignments.update(saved_assign)
    for j in range(len(bay_placed)):
        bay_placed[j][:] = saved_placed[j]
        bay_schedule[j][:] = saved_sched[j]
    bay_loads[:] = saved_loads
    return best_obj


def _try_lns(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
             assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline):
    """Attempt one LNS kick if time permits. Returns (new_obj, kick_helped)."""
    if not (_LNS and time.monotonic() < deadline - _LNS_MIN):
        return best_obj, False
    kicked = _lns_kick(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                       assignments, bay_placed, bay_schedule, bay_loads, best_obj)
    if kicked < best_obj - 1e-6:
        return kicked, True
    return best_obj, False


def _engine_phase(prob_info: dict, bays: list[Bay],
                  blocks_data: list[dict], bay_weights: list[float],
                  w1: float, w2: float, w3: float,
                  assignments: dict,
                  bay_placed: list, bay_schedule: list, bay_loads: list,
                  best_obj: float, deadline: float,
                  sweep_break: bool, rebal_inloop: bool,
                  tracker: _BestSeen) -> float:
    """
    One reinsertion regime: alternate tardiness-first reinsertion (with the given
    sweep_break) and the make-room pass until neither improves or the deadline.
    When rebal_inloop, also run a Z2/Z3 bay-rebalance pass every outer iteration.
    Mutates state in-place; returns the new best_obj.

    Offers the post-iteration state to `tracker` (best-seen true-obj snapshot) every
    outer iteration, since the approx objective steered here can drift above the true
    one when rebalance is active -- see _BestSeen.
    """
    stall = 0
    # Per-iteration time slice: cap how long any single outer iteration's passes
    # may grind, so a basin-floor-reached iteration can't burn the whole deadline
    # (see _ITER_SLICE). Disabled (slice == full budget) when _PLATEAU is off.
    phase_budget = max(deadline - time.monotonic(), 0.0)
    slice_len = phase_budget * _ITER_SLICE if _PLATEAU else phase_budget
    for _outer in range(50):
        if time.monotonic() >= deadline:
            break
        before = best_obj
        # Plateau is measured on the TRUE objective, not the approx best_obj:
        # the in-loop rebalance keeps lowering the approx every iteration even
        # when the kept (true) solution is stuck, so the approx never looks
        # plateaued (see _BestSeen). When best-seen is off, approx is all we have.
        true_before = tracker.true_obj if tracker is not None else best_obj
        iter_deadline = min(deadline, time.monotonic() + slice_len)
        # Tardiness/preference reinsertion to convergence
        best_obj, _ = _reinsertion_sweep(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, best_obj, iter_deadline,
            sweep_break=sweep_break)
        # 2-block coordinated moves for crane-blocked tardy blocks
        if time.monotonic() < iter_deadline:
            _make_room_pass(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                            assignments, bay_placed, bay_schedule, bay_loads,
                            best_obj, iter_deadline)
            best_obj = _compute_objective_approx(prob_info, assignments,
                                                 bay_loads, bay_weights)
        if rebal_inloop and time.monotonic() < iter_deadline:
            best_obj = _bay_rebalance_pass(
                prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                assignments, bay_placed, bay_schedule, bay_loads, best_obj, iter_deadline)
        if tracker is not None:
            tracker.offer(assignments)  # snapshot best true-obj state seen
        if best_obj >= before - 1e-6:
            best_obj, kick_helped = _try_lns(
                prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline)
            if kick_helped:
                stall = 0
                continue
            break
        # Plateau yield: true-obj gain too small for several iterations running ->
        # this basin is exhausted; stop so Phase 4 can try a different start.
        true_now = tracker.true_obj if tracker is not None else best_obj
        if _PLATEAU and (true_before - true_now) < _PLATEAU_EPS * max(abs(true_before), 1.0):
            stall += 1
            if stall >= _PLATEAU_PATIENCE:
                break
        else:
            stall = 0
    return best_obj


def _reinsertion_engine(prob_info: dict, bays: list[Bay],
                         blocks_data: list[dict], bay_weights: list[float],
                         w1: float, w2: float, w3: float,
                         assignments: dict,
                         bay_placed: list, bay_schedule: list, bay_loads: list,
                         best_obj: float, deadline: float) -> tuple[dict, float]:
    """
    Core improvement engine. Runs the reinsertion regime(s), then a final Z2/Z3
    bay-rebalance pass. All moves are gated by the incremental feasibility checker
    and accepted only on strict objective improvement.

    Regime is chosen per-instance (see ogc2026-break-regime-tradeoff):
      * n_bays <= 2 (when _BAY2_RULE): the zero-contribution break + in-loop
        rebalance are useless -- bay-rebalance has <=1 swap target -- so run a
        single FULL sweep (sweep_break=False). This is what cracks prob_1
        (156k vs 302k); other 2-bay reals (prob_4, prob_8) tie either way.
      * otherwise: sweep_break=True (tardy-focused throughput) + rebalance every
        outer iteration. Holds the big wins (prob_11/14/18/20) and fixes prob_13.
    Env vars (_SWEEP_BREAK/_REBAL_INLOOP/_TWO_PHASE) override the >=3-bay config
    for A/B isolation; set OGC_BAY2_RULE=0 to disable the 2-bay special case.
    """
    if _BAY2_RULE and len(bays) <= 2:
        sweep_break, rebal_inloop, two_phase = False, False, False
    else:
        sweep_break, rebal_inloop, two_phase = _SWEEP_BREAK, _REBAL_INLOOP, _TWO_PHASE

    # best-seen tracker, seeded with the (feasible) incoming baseline state so we can
    # never return worse than baseline and never return a rebalance-wandered last state.
    # None when disabled (OGC_BEST_SEEN=0) -> old last-state behavior, no snapshot cost.
    tracker = _BestSeen(prob_info, assignments, best_obj) if _BEST_SEEN else None

    if two_phase:
        best_obj = _engine_phase(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline,
            sweep_break=True, rebal_inloop=rebal_inloop, tracker=tracker)
        if time.monotonic() < deadline:
            best_obj = _engine_phase(
                prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline,
                sweep_break=False, rebal_inloop=rebal_inloop, tracker=tracker)
    else:
        best_obj = _engine_phase(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline,
            sweep_break=sweep_break, rebal_inloop=rebal_inloop, tracker=tracker)

    # --- Bay-rebalance pass: relocate/swap blocks across bays to cut Z2/Z3 ---
    # The reinsertion loop only proposes one (best-scored) bay per block, so it
    # misses global workload-balance improvements. This pass explicitly tries
    # relocating every block to each other bay.
    # Skipped when plateau-yield already ran rebalance every outer iteration
    # (rebal_inloop): the final pass would be redundant and grind the budget the
    # yield just freed for Phase 4. Kept for regimes that never rebalanced in-loop.
    if time.monotonic() < deadline and not (_PLATEAU and rebal_inloop):
        best_obj = _bay_rebalance_pass(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline)
        if tracker is not None:
            tracker.offer(assignments)  # snapshot after the final rebalance too

    # SA phase: explore uphill moves to escape the greedy local optimum. Capped at
    # _SA_FRAC of remaining budget so Phase-4 restarts (which run after this function
    # returns) still have meaningful time to explore different starting basins.
    now = time.monotonic()
    if now < deadline:
        sa_deadline = now + (deadline - now) * _SA_FRAC
        best_obj = _sa_phase(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads, best_obj, sa_deadline)
        if tracker is not None:
            tracker.offer(assignments)

    # Return the best TRUE-objective state seen, not the last (possibly wandered) one.
    if tracker is not None:
        return {"operations": _build_operations(tracker.assign)}, tracker.true_obj
    return {"operations": _build_operations(assignments)}, best_obj


# ---------------------------------------------------------------------------
# Gurobi bay-assignment pre-solver (Phase 1.5)
# ---------------------------------------------------------------------------

def _conflict_overlaps(blocks_data: list[dict]) -> list[tuple[int, int, float]]:
    """Return top-_GUROBI_PAIRS (i, k, severity) pairs by crane-contention severity.

    Busy window for block i: [release_i, release_i + proc_i].
    Severity = min(proc_i, proc_k) * overlap / max_window -- expected extra wait days
    if both blocks land in the same bay. Only the highest-severity pairs are kept:
    low-severity pairs barely affect the MIP objective but each adds n_bays linearization
    constraints, dominating model-build time on large instances.
    """
    overlaps = []
    for i in range(len(blocks_data)):
        ri, pi, di = (blocks_data[i]["release_time"],
                      blocks_data[i]["processing_time"],
                      blocks_data[i]["due_date"])
        for k in range(i + 1, len(blocks_data)):
            rk, pk, dk = (blocks_data[k]["release_time"],
                          blocks_data[k]["processing_time"],
                          blocks_data[k]["due_date"])
            ov = max(0.0, min(ri + pi, rk + pk) - max(ri, rk))
            if ov > 0.0:
                sev = min(pi, pk) * ov / max(di - ri, dk - rk, 1)
                overlaps.append((i, k, sev))
    overlaps.sort(key=lambda t: -t[2])
    return overlaps[:_GUROBI_PAIRS]


def _gurobi_add_constraints(m, x, z, load, Z2hi, Z2lo,
                            overlaps, blocks_data, bay_weights, n_bays, n_blk):
    import gurobipy as gp
    for i in range(n_blk):
        m.addConstr(gp.quicksum(x[i, j] for j in range(n_bays)) == 1)
    for j in range(n_bays):
        m.addConstr(load[j] == gp.quicksum(
            x[i, j] * blocks_data[i]["workload"] for i in range(n_blk)))
        m.addConstr(Z2hi >= bay_weights[j] * load[j])
        m.addConstr(Z2lo <= bay_weights[j] * load[j])
    for p, (i, k, _) in enumerate(overlaps):
        for j in range(n_bays):
            m.addConstr(z[p] >= x[i, j] + x[k, j] - 1)


def _gurobi_warmstart(x, warm_assign, n_bays):
    for i, wj in warm_assign.items():
        for j in range(n_bays):
            x[i, j].Start = 1.0 if j == wj else 0.0


def _gurobi_bay_assign(prob_info: dict, blocks_data: list[dict],
                       bay_weights: list[float],
                       w1: float, w2: float, w3: float,
                       gurobi_deadline: float,
                       warm_assign: dict | None = None) -> dict | None:
    """
    Conflict-minimizing bay-assignment MIP. Returns {block_id: bay_j} or None.

    Objective: w1 * crane-contention proxy + w2 * workload-imbalance + w3 * preferences.
    The Z1 proxy penalizes overlapping-window block pairs in the same bay (one will
    wait for the other -> tardiness). z[pair] variables relaxed to [0,1].
    """
    try:
        import gurobipy as gp
        from gurobipy import GRB
    except ImportError:
        return None

    n_bays   = len(prob_info["bays"])
    n_blk    = len(blocks_data)
    overlaps = _conflict_overlaps(blocks_data)
    tl       = max(1.0, gurobi_deadline - time.monotonic())

    env = gp.Env(empty=True)
    env.setParam("OutputFlag", 0)
    env.start()
    m = gp.Model(env=env)
    m.setParam("TimeLimit", tl)
    m.setParam("MIPGap", 0.02)

    x    = m.addVars(n_blk, n_bays, vtype=GRB.BINARY, name="x")
    z    = m.addVars(len(overlaps), vtype=GRB.CONTINUOUS, lb=0.0, ub=1.0, name="z")
    load = m.addVars(n_bays, lb=0.0, name="load")
    Z2hi = m.addVar(lb=0.0, name="Z2hi")
    Z2lo = m.addVar(lb=0.0, name="Z2lo")

    _gurobi_add_constraints(m, x, z, load, Z2hi, Z2lo,
                            overlaps, blocks_data, bay_weights, n_bays, n_blk)
    if warm_assign:
        _gurobi_warmstart(x, warm_assign, n_bays)

    obj = (gp.quicksum(w1 * sev * z[p] for p, (i, k, sev) in enumerate(overlaps))
           + w2 * (Z2hi - Z2lo)
           + w3 * gp.quicksum(
               x[i, j] * blocks_data[i]["bay_preferences"][j]
               for i in range(n_blk) for j in range(n_bays)))
    m.setObjective(obj, GRB.MINIMIZE)
    m.optimize()

    if m.SolCount == 0:
        return None
    return {i: max(range(n_bays), key=lambda j: x[i, j].X) for i in range(n_blk)}


def _phase_gurobi(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                  best_sol, best_obj, best_box, engine_deadline):
    """Run Phase 1.5: Gurobi bay assignment + hint application. Returns (best_sol, best_obj).

    Adopts the Gurobi-hinted state for the engine to start from ONLY if it is feasible
    AND strictly better than the baseline. A worse-but-different start is rejected: we
    cannot validate that gamble locally (the server's commercial license runs the MIP;
    our size-limited one cannot), and feeding the engine a worse state risks returning
    below baseline. So Phase 1.5 is a pure improvement-or-noop -- it can never regress.
    """
    if not _GUROBI or (engine_deadline - time.monotonic()) <= _GUROBI_T + 15.0:
        return best_sol, best_obj
    gurobi_deadline = time.monotonic() + _GUROBI_T
    warm = {bid: a["bay_id"] for bid, a in _parse_solution(prob_info, best_sol)[0].items()}
    print(f"[Alg] Phase 1.5: Gurobi bay assignment ({_GUROBI_T:.0f}s) ...")
    try:
        hint = _gurobi_bay_assign(prob_info, blocks_data, bay_weights,
                                  w1, w2, w3, gurobi_deadline, warm_assign=warm)
    except Exception as e:
        print(f"[Alg] Gurobi failed ({e}) -- skipping.")
        return best_sol, best_obj
    if hint is None:
        print("[Alg] Gurobi unavailable or no solution -- skipping.")
        return best_sol, best_obj
    apply_dl = min(time.monotonic() + 5.0, engine_deadline)
    tmp_assign, tmp_placed, tmp_sched, tmp_loads = _parse_solution(prob_info, best_sol)
    moved = _apply_bay_hints(hint, prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                             tmp_assign, tmp_placed, tmp_sched, tmp_loads, apply_dl)
    hint_sol = {"operations": _build_operations(tmp_assign)}
    rh = check_feasibility(prob_info, hint_sol)
    if rh["feasible"] and rh["objective"] < best_obj - 1e-6:
        best_sol = hint_sol
        best_obj = rh["objective"]
        best_box[0] = best_sol
        print(f"[Alg] Gurobi hints adopted: moved={moved} obj={best_obj:.2f} "
              f"(Z1={rh['obj1']:.1f} Z2={rh['obj2']:.1f} Z3={rh['obj3']:.1f})")
    elif rh["feasible"]:
        print(f"[Alg] Gurobi hints feasible but not better "
              f"({rh['objective']:.2f} >= {best_obj:.2f}) -- keeping baseline for engine.")
    else:
        print(f"[Alg] Gurobi hint state infeasible (stage={rh['stage']}) -- keeping baseline.")
    return best_sol, best_obj


def _apply_bay_hints(hint_assign: dict,
                     prob_info: dict, bays: list[Bay],
                     blocks_data: list[dict], bay_weights: list[float],
                     w1: float, w2: float, w3: float,
                     assignments: dict, bay_placed: list,
                     bay_schedule: list, bay_loads: list,
                     deadline: float) -> int:
    """
    Attempt to move each block to its Gurobi-hinted bay. No objective gate --
    we accept any feasible placement in the target bay to let the engine explore
    a structurally different region. Falls back to best available bay if the
    target is infeasible. Returns number of blocks successfully moved to hint bay.
    """
    # Process in release-time order so early blocks settle first (fewer conflicts).
    to_move = sorted(
        [bid for bid in hint_assign
         if bid in assignments and hint_assign[bid] != assignments[bid]["bay_id"]],
        key=lambda bid: blocks_data[bid]["release_time"])

    moved = 0
    for bid in to_move:
        if time.monotonic() >= deadline:
            break
        if bid not in assignments or assignments[bid]["bay_id"] == hint_assign[bid]:
            continue
        target_j = hint_assign[bid]
        old = _remove_block(bid, assignments, bay_placed, bay_schedule,
                            bay_loads, blocks_data)
        new = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                               bay_loads, bay_weights, w1, w2, w3,
                               restrict_bay=target_j)
        if new is None:
            # Target bay infeasible -- try any bay.
            new = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                                   bay_loads, bay_weights, w1, w2, w3)
        if new is None:
            _insert_block(old, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
        else:
            _insert_block(new, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            if new["bay_id"] == target_j:
                moved += 1
    return moved


def _fast_candidate_positions(bay_w, bay_h, placed_blocks, blk_bb):
    """
    Drop-in replacement for bg._candidate_positions that bounds the candidate set
    on crowded bays. The baseline builds the full cross-product of every placed
    block's right/top edge (O(P^2) candidates), which combined with the per-
    candidate slot search makes placement ~O(P^3). On a crowded bay we keep only
    the _FAST_K smallest x and y edges (the bottom-left region the fill heuristic
    favors anyway), capping candidates to _FAST_K^2.

    TIME-AWARE, like the entry cap: the position cap only kicks in once
    _CONSTRUCT_DEADLINE has passed. Before it (or when budget is ample), the full
    cross-product is returned -- byte-identical to the baseline -- so congested
    instances that finish construction in time keep their best placement and do
    not regress (the always-on cap pushed prob_13/14/18 into a worse basin: prob_13
    156379 -> 180198). Only a construction that would overrun the budget gets the
    capped tail, which buys the engine its time on the dense set-2 instances.
    """
    lx0, ly0, lx1, ly1 = blk_bb
    xs = {max(0, math.ceil(-lx0))}
    ys = {max(0, math.ceil(-ly0))}
    for b in placed_blocks:
        bb = b.bounding_rect()
        xs.add(math.ceil(bb[2] - lx0))
        ys.add(math.ceil(bb[3] - ly0))
    sx, sy = sorted(xs), sorted(ys)
    if (len(placed_blocks) > _FAST_MIN and _CONSTRUCT_DEADLINE is not None
            and time.monotonic() > _CONSTRUCT_DEADLINE):
        sx, sy = sx[:_FAST_K_ACTIVE], sy[:_FAST_K_ACTIVE]
    candidates = []
    for x in sx:
        for y in sy:
            if x + lx1 <= bay_w + 1e-6 and y + ly1 <= bay_h + 1e-6:
                candidates.append((int(x), int(y)))
    return candidates


def _entry_capped_slot(new_blk, bay, placed_in_bay, schedule_in_bay,  # noqa: C901
                       r_time, proc):
    """Time-aware drop-in for bg._find_earliest_slot. The body is a faithful copy
    of the baseline's: it tries candidate entry times in ascending order and
    returns the first that passes the Stage-2/3/4 crane and collision checks. The
    ONLY change is that once _CONSTRUCT_DEADLINE has passed, just the _ENTRY_TIGHT
    earliest entries are tried -- so on a huge instance the last blocks are placed
    quickly and construction finishes in time, rather than spending the whole
    budget on Shapely crane checks and overrunning into the trivial fallback.

    Before the deadline (or when _CONSTRUCT_DEADLINE is None) the full entry set is
    used, identical to the baseline. This never produces a false-feasible slot:
    check_feasibility gates the final solution, and a too-aggressive cap only makes
    placement rougher, which the repair pass and engine recover."""
    cap = (_ENTRY_TIGHT if (_CONSTRUCT_DEADLINE is not None
                            and time.monotonic() > _CONSTRUCT_DEADLINE) else None)
    candidate_entries = sorted({r_time} | {e for _, e in schedule_in_bay if e > r_time})
    if cap is not None:
        candidate_entries = candidate_entries[:cap]

    for entry_candidate in candidate_entries:
        entry  = max(r_time, entry_candidate)
        exit_t = entry + proc
        present_at_entry = [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a < entry < e]
        if bg.check_entry(bay, present_at_entry, new_blk, fast=True):
            continue
        present_at_exit = [new_blk] + [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a < exit_t < e]
        if bg.check_exit(bay, present_at_exit, new_blk, fast=True):
            continue
        s4_blocked = False
        for b_other, (a_other, e_other) in zip(placed_in_bay, schedule_in_bay):
            if a_other < entry or e_other > exit_t:
                continue
            if not bg._time_overlaps(entry, exit_t, a_other, e_other):
                continue
            if bg.check_collisions(bay, [new_blk, b_other]):
                s4_blocked = True
                break
        if s4_blocked:
            continue
        return entry, exit_t
    return None, None


def _run_baseline(prob_info: dict, budget: float,
                  construct_deadline: float | None = None) -> dict:
    """Phase-1 baseline build. Swaps two bounded helpers into bg for the duration
    (their file ships unmodified): _fast_candidate_positions caps candidate
    POSITIONS on crowded bays, and _entry_capped_slot caps candidate ENTRY times
    once construct_deadline passes. Both keep dense instances from overrunning the
    budget into the trivial fallback while leaving placement uncapped whenever
    there is time for it. construct_deadline=None leaves entries uncapped."""
    if not _FAST_PLACE and not _ENTRY_CAP_ON:
        return bg.greedyalgorithm(prob_info, budget)
    global _FAST_K_ACTIVE, _CONSTRUCT_DEADLINE
    n = len(prob_info["blocks"])
    _FAST_K_ACTIVE = max(6, min(_FAST_K, 1800 // max(n, 1)))
    # Both the position cap (_fast_candidate_positions) and the entry cap
    # (_entry_capped_slot) gate on this deadline, so set it whenever either is on.
    _CONSTRUCT_DEADLINE = (construct_deadline
                           if (_ENTRY_CAP_ON or _FAST_PLACE) else None)
    orig_cand, orig_slot = bg._candidate_positions, bg._find_earliest_slot
    if _FAST_PLACE:
        bg._candidate_positions = _fast_candidate_positions
    if _ENTRY_CAP_ON:
        bg._find_earliest_slot = _entry_capped_slot
    try:
        return bg.greedyalgorithm(prob_info, budget)
    finally:
        bg._candidate_positions = orig_cand
        bg._find_earliest_slot = orig_slot
        _FAST_K_ACTIVE = _FAST_K
        _CONSTRUCT_DEADLINE = None


def _conservative_slot(new_blk, bay, placed_in_bay, schedule_in_bay,
                       r_time, proc):
    """
    Drop-in replacement for bg._find_earliest_slot with the PRE-Jun-12
    co-presence semantics: a block entering at the same time-point is treated
    as already present (a_k <= entry, vs the official strict a_k < entry), and
    boundary-equal blocks are excluded from the stage-4 interior pre-check.

    Strictly conservative vs the official checker, so every slot it returns is
    also valid under the relaxed rules. The baseline greedy built on these
    semantics spreads same-time entries apart, which lands the engine in a
    different (sometimes much better) basin -- recovering it is the whole point
    of the Phase-4 second start (see ogc2026-june12-update: prob_2 12,510 ->
    5,480; prob_12 257,837 -> 126,231).
    """
    candidate_entries = sorted(
        {r_time} | {e for _, e in schedule_in_bay if e > r_time})

    for entry_candidate in candidate_entries:
        entry = max(r_time, entry_candidate)
        exit_t = entry + proc

        present_at_entry = [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a <= entry < e
        ]
        if check_entry(bay, present_at_entry, new_blk, fast=True):
            continue

        present_at_exit = [new_blk] + [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a < exit_t < e
        ]
        if check_exit(bay, present_at_exit, new_blk, fast=True):
            continue

        s4_blocked = False
        for b_other, (a_other, e_other) in zip(placed_in_bay, schedule_in_bay):
            if a_other <= entry or e_other >= exit_t:
                continue
            if not (entry < e_other and a_other < exit_t):
                continue
            if check_collisions(bay, [new_blk, b_other]):
                s4_blocked = True
                break
        if s4_blocked:
            continue

        return entry, exit_t

    return None, None


def _conservative_start(prob_info: dict, baseline_cost: float,
                        engine_deadline: float):
    """
    Build the Phase-4 second start: the baseline greedy re-run under
    conservative slot semantics (caller must have _conservative_slot swapped
    into bg). Budgeted from the observed Phase-1 cost; returns parsed state or
    None when the remaining budget can't fit another baseline build.
    """
    budget = min(baseline_cost + 10.0,
                 0.5 * (engine_deadline - time.monotonic()))
    if budget < 5.0:
        return None
    with redirect_stdout(StringIO()):
        sol = bg.greedyalgorithm(prob_info, budget)
    return _parse_solution(prob_info, sol)


def _shake(prob_info: dict, bays: list[Bay], blocks_data: list[dict],
           bay_weights: list[float], w1: float, w2: float, w3: float,
           assignments: dict, bay_placed: list, bay_schedule: list,
           bay_loads: list, rng: random.Random, deadline: float) -> None:
    """
    Ruin-and-recreate perturbation: remove ~12% of blocks (half tardiest, half
    random), then greedily reinsert them in random order. Individual reinsertions
    are gated by the incremental checker, but the combined result is NOT
    guaranteed feasible (forced placements) -- the caller must full-check.
    """
    bids = list(assignments.keys())
    k = min(len(bids), max(4, len(bids) // 8))
    tardy = sorted(bids, key=lambda b: -max(
        0.0, assignments[b]["exit"] - blocks_data[b]["due_date"]))
    chosen = set(tardy[:k // 2])
    while len(chosen) < k:
        chosen.add(bids[rng.randrange(len(bids))])
    removed = [_remove_block(bid, assignments, bay_placed, bay_schedule,
                             bay_loads, blocks_data) for bid in chosen]
    rng.shuffle(removed)
    for old in removed:
        bid = old["block_id"]
        new = None
        if time.monotonic() < deadline:
            new = _try_place_block(bid, prob_info, bays, bay_placed,
                                   bay_schedule, bay_loads, bay_weights,
                                   w1, w2, w3)
        if new is None or not _incr_feasible_insert(prob_info, bays,
                                                    assignments, bid, new):
            if _incr_feasible_insert(prob_info, bays, assignments, bid, old):
                new = old
            else:
                new = _force_place_assign(bid, prob_info, bays, bay_schedule)
        _insert_block(new, bay_placed, bay_schedule, bay_loads,
                      blocks_data, assignments)


def _restart_candidate(prob_info: dict, bays: list[Bay],
                       blocks_data: list[dict], bay_weights: list[float],
                       w1: float, w2: float, w3: float,
                       state, engine_deadline: float):
    """Run repair (if needed) + engine on a fresh start state; return the
    full-checked (solution, result) or None if it never reached feasibility."""
    assignments, bay_placed, bay_schedule, bay_loads = state
    cand = {"operations": _build_operations(assignments)}
    with redirect_stdout(StringIO()):
        r0 = check_feasibility(prob_info, cand)
    if not r0["feasible"]:
        ok = _repair_to_feasible(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads,
            min(time.monotonic() + 10.0, engine_deadline))
        if not ok:
            return None
        with redirect_stdout(StringIO()):
            r0 = check_feasibility(
                prob_info, {"operations": _build_operations(assignments)})
        if not r0["feasible"]:
            return None
    cand_sol, _ = _reinsertion_engine(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        assignments, bay_placed, bay_schedule, bay_loads,
        r0["objective"], engine_deadline)
    with redirect_stdout(StringIO()):
        rc = check_feasibility(prob_info, cand_sol)
    return cand_sol, rc


def _conservative_iteration(prob_info: dict, bays: list[Bay],
                            blocks_data: list[dict], bay_weights: list[float],
                            w1: float, w2: float, w3: float,
                            baseline_cost: float, engine_deadline: float):
    """
    Phase-4 iteration 1: the full conservative pipeline (baseline rebuild +
    engine) with _conservative_slot swapped into bg for its whole duration --
    the engine's slot lookups must use the same semantics that shaped the
    start, or the basin isn't reproduced. Returns _restart_candidate's result.
    """
    orig_slot = bg._find_earliest_slot
    bg._find_earliest_slot = _conservative_slot
    try:
        state = _conservative_start(prob_info, baseline_cost, engine_deadline)
        if state is None:
            return None
        return _restart_candidate(prob_info, bays, blocks_data, bay_weights,
                                  w1, w2, w3, state, engine_deadline)
    finally:
        bg._find_earliest_slot = orig_slot


def _legacy_iteration(prob_info: dict, bays: list[Bay],
                      blocks_data: list[dict], bay_weights: list[float],
                      w1: float, w2: float, w3: float,
                      baseline_cost: float, engine_deadline: float):
    """
    Phase-4 iteration: rebuild the start from the legacy (pre-Jun-12) baseline,
    then run the engine. The legacy baseline carries old slot AND old placement
    together, reproducing the exact old basin that beats the current baseline on
    prob_5/6/12. No slot swap is needed (the legacy module is self-contained);
    the engine then runs under the current relaxed semantics, which can only
    match-or-exceed the old basin (best-seen protects the floor). Returns
    _restart_candidate's result, or None when legacy is unavailable or there is
    no budget for another baseline build.

    Legacy placement may go out of bounds on trap-block instances; such starts
    come back infeasible and are repaired-or-discarded by _restart_candidate, so
    this can never ship an infeasible solution.
    """
    if _legacy is None:
        return None
    budget = min(baseline_cost + 10.0,
                 0.5 * (engine_deadline - time.monotonic()))
    if budget < 5.0:
        return None
    with redirect_stdout(StringIO()):
        sol = _legacy.greedyalgorithm(prob_info, budget)
    state = _parse_solution(prob_info, sol)
    return _restart_candidate(prob_info, bays, blocks_data, bay_weights,
                              w1, w2, w3, state, engine_deadline)


def _alns_regret_repair(unplaced: list[int], prob_info: dict, bays: list[Bay],
                        blocks_data: list[dict], bay_weights: list[float],
                        w1: float, w2: float, w3: float,
                        assignments: dict,
                        bay_placed: list, bay_schedule: list,
                        bay_loads: list) -> None:
    """Regret-2 repair: compute per-bay best scores for each unplaced block, then
    insert blocks in descending order of regret (second_best - best). Blocks with
    few good bay options are placed first, before their preferred slots fill up.
    Falls back to _force_place_assign for blocks that fit nowhere.
    """
    n_bays = len(bays)
    scored = []
    for bid in unplaced:
        bay_results = []
        for j in range(n_bays):
            result = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule,
                                      bay_loads, bay_weights, w1, w2, w3,
                                      restrict_bay=j, return_score=True)
            if result[0] is not None:
                bay_results.append((result[1], result[0]))  # (score, assign)
        if not bay_results:
            regret = float("inf")  # nowhere to go -> most constrained
            best_assign = None
        else:
            bay_results.sort()
            best_score = bay_results[0][0]
            second_score = bay_results[1][0] if len(bay_results) > 1 else best_score + 1e9
            regret = second_score - best_score
            best_assign = bay_results[0][1]
        scored.append((regret, bid, best_assign))

    scored.sort(key=lambda x: -x[0])  # highest regret first
    for _, bid, best_assign in scored:
        if best_assign is None or not _incr_feasible_insert(
                prob_info, bays, assignments, bid, best_assign):
            best_assign = _force_place_assign(bid, prob_info, bays, bay_schedule)
        _insert_block(best_assign, bay_placed, bay_schedule, bay_loads,
                      blocks_data, assignments)


def _alns_phase(prob_info: dict, bays: list[Bay],
                blocks_data: list[dict], bay_weights: list[float],
                w1: float, w2: float, w3: float,
                best_sol: dict, best_obj: float, best_box: list,
                engine_deadline: float, rng: random.Random) -> tuple[dict, float]:
    """Adaptive LNS: many fast destroy+regret-repair iterations on the incumbent,
    followed by one engine polish on the best found. Replaces Phase-4 shake loop.
    """
    n = len(prob_info["blocks"])
    k = max(8, int(n * _ALNS_K_FRAC))
    it = 0
    polish_reserve = 35.0  # seconds reserved for final engine polish

    while time.monotonic() < engine_deadline - polish_reserve:
        it += 1
        assignments, bay_placed, bay_schedule, bay_loads = _parse_solution(
            prob_info, best_sol)

        # destroy: 2/3 most-tardy + 1/3 random
        tardy_order = sorted(
            assignments.keys(),
            key=lambda b: -max(0.0, assignments[b]["exit"] - blocks_data[b]["due_date"]))
        k_tardy = max(1, k * 2 // 3)
        to_remove = list(tardy_order[:k_tardy])
        pool = [b for b in tardy_order[k_tardy:] if b not in set(to_remove)]
        if pool:
            to_remove += rng.sample(pool, min(k - k_tardy, len(pool)))

        for bid in to_remove:
            _remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)

        # regret-2 repair
        _alns_regret_repair(to_remove, prob_info, bays, blocks_data, bay_weights,
                            w1, w2, w3, assignments, bay_placed, bay_schedule, bay_loads)

        cand_sol = {"operations": _build_operations(assignments)}
        with redirect_stdout(StringIO()):
            rc = check_feasibility(prob_info, cand_sol)
        if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
            best_obj = rc["objective"]
            best_sol = cand_sol
            best_box[0] = best_sol
            print(f"[Alg] ALNS it={it}: obj={best_obj:.2f} "
                  f"(Z1={rc['obj1']:.1f})")

    # final engine polish on the ALNS best
    remain = engine_deadline - time.monotonic()
    if remain > 5.0:
        assignments, bay_placed, bay_schedule, bay_loads = _parse_solution(
            prob_info, best_sol)
        cand_sol, _ = _reinsertion_engine(
            prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
            assignments, bay_placed, bay_schedule, bay_loads,
            best_obj, engine_deadline)
        with redirect_stdout(StringIO()):
            rc = check_feasibility(prob_info, cand_sol)
        if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
            best_obj = rc["objective"]
            best_sol = cand_sol
            best_box[0] = best_sol
            print(f"[Alg] ALNS polish: obj={best_obj:.2f}")

    return best_sol, best_obj


def _adopt_if_better(out, best_sol, best_obj, best_box, tag="Restart"):
    """Check a (sol, result) candidate and adopt if strictly better. Returns (sol, obj)."""
    if out is None:
        return best_sol, best_obj
    cand_sol, rc = out
    if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
        print(f"[Alg] {tag} improved: obj={rc['objective']:.2f}")
        best_box[0] = cand_sol
        return cand_sol, rc["objective"]
    return best_sol, best_obj


def _run_fixed_starts(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                      best_sol, best_obj, best_box, baseline_cost, engine_deadline):
    """Run legacy then conservative starts; adopt each if better. Returns (sol, obj)."""
    for fn in (_legacy_iteration, _conservative_iteration):
        if time.monotonic() >= engine_deadline - 3.0:
            break
        try:
            out = fn(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                     baseline_cost, engine_deadline)
        except _Timeout:
            raise
        except Exception as e:
            print(f"[Alg] Fixed-start failed ({e}) -- skipping.")
            continue
        best_sol, best_obj = _adopt_if_better(out, best_sol, best_obj, best_box)
    return best_sol, best_obj


def _shake_loop(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                best_sol, best_obj, best_box, engine_deadline, rng):
    """Shake-and-restart loop (fallback when ALNS is off)."""
    while time.monotonic() < engine_deadline - 3.0:
        try:
            assignments, bay_placed, bay_schedule, bay_loads = \
                _parse_solution(prob_info, best_sol)
            _shake(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                   assignments, bay_placed, bay_schedule, bay_loads,
                   rng, engine_deadline)
            out = _restart_candidate(
                prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                (assignments, bay_placed, bay_schedule, bay_loads), engine_deadline)
        except _Timeout:
            raise
        except Exception as e:
            print(f"[Alg] Shake failed ({e}) -- continuing.")
            continue
        best_sol, best_obj = _adopt_if_better(out, best_sol, best_obj, best_box)
    return best_sol, best_obj


def _phase_restarts(prob_info: dict, bays: list[Bay],
                    blocks_data: list[dict], bay_weights: list[float],
                    w1: float, w2: float, w3: float,
                    best_sol: dict, best_obj: float, best_box: list,
                    baseline_cost: float, engine_deadline: float):
    """Phase 4: legacy + conservative starts, then ALNS (or shake fallback).

    Improvement-or-noop: candidates adopted only when feasible AND strictly
    better, so this phase can never lose ground. No-op when no budget.
    """
    if not _RESTARTS or time.monotonic() >= engine_deadline - 3.0:
        return best_sol, best_obj
    print(f"[Alg] Phase 4: restarts "
          f"({engine_deadline - time.monotonic():.1f}s budget) ...")
    rng = random.Random(0x5EED)
    best_sol, best_obj = _run_fixed_starts(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        best_sol, best_obj, best_box, baseline_cost, engine_deadline)
    if time.monotonic() >= engine_deadline - 3.0:
        return best_sol, best_obj
    if _ALNS:
        return _alns_phase(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                           best_sol, best_obj, best_box, engine_deadline, rng)
    return _shake_loop(prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
                       best_sol, best_obj, best_box, engine_deadline, rng)


def _make_room_pass(prob_info: dict, bays: list[Bay],  # noqa: C901 - validated engine pass, refactor deferred until post-competition
                    blocks_data: list[dict], bay_weights: list[float],
                    w1: float, w2: float, w3: float,
                    assignments: dict, bay_placed: list, bay_schedule: list,
                    bay_loads: list, best_obj: float, deadline: float) -> None:
    """
    For each remaining tardy block X, try a 2-block coordinated move:
    1. Remove X and find its best early-entry candidate new_X.
    2. Find all blocks that conflict with new_X (crane or spatial).
    3. For each conflicting block B: remove B jointly, place X at new_X,
       then find B a new placement in the resulting state.
    4. Accept the 2-block move only if the total objective strictly improves.
    Mutates assignments/bay_placed/bay_schedule/bay_loads in-place.
    """
    tardy_bids = sorted(
        [bid for bid, a in assignments.items()
         if a["exit"] > blocks_data[bid]["due_date"]],
        key=lambda bid: -(assignments[bid]["exit"] - blocks_data[bid]["due_date"]))

    for Xbid in tardy_bids:
        if time.monotonic() >= deadline:
            break
        Xa_cur = assignments[Xbid]

        if time.monotonic() >= deadline:
            break
        old_X = _remove_block(Xbid, assignments, bay_placed, bay_schedule,
                               bay_loads, blocks_data)
        if time.monotonic() >= deadline:
            _insert_block(old_X, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            break
        new_X = _try_place_block(Xbid, prob_info, bays, bay_placed, bay_schedule,
                                  bay_loads, bay_weights, w1, w2, w3)
        if new_X is None or max(0, new_X["exit"] - blocks_data[Xbid]["due_date"]) >= max(0, Xa_cur["exit"] - blocks_data[Xbid]["due_date"]):
            _insert_block(old_X, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            continue

        # Find all conflicting blocks for new_X
        jNew, eNew, xNew = new_X["bay_id"], new_X["entry"], new_X["exit"]
        X_blk = _blk(prob_info, Xbid, new_X)
        bay = bays[jNew]
        same_bay = [(bid, a) for bid, a in assignments.items() if a["bay_id"] == jNew]

        if time.monotonic() >= deadline:
            _insert_block(old_X, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            break

        blocker_ids = set()
        present_at_entry = [_blk(prob_info, bid, a) for bid, a in same_bay
                            if a["entry"] <= eNew and a["exit"] > eNew]
        for o in check_entry(bay, present_at_entry, X_blk):
            if o.existing_block.block_id != Xbid:
                blocker_ids.add(o.existing_block.block_id)
        for bid, a in same_bay:
            eY, xY = a["entry"], a["exit"]
            Y = _blk(prob_info, bid, a)
            if eNew <= eY < xNew and check_entry(bay, [X_blk], Y, fast=True):
                blocker_ids.add(bid)
            if eNew < xY <= xNew and check_exit(bay, [X_blk], Y, fast=True):
                blocker_ids.add(bid)
            if eY < xNew and eNew < xY and check_collisions(bay, [X_blk, Y]):
                blocker_ids.add(bid)

        if not blocker_ids:
            _insert_block(old_X, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)
            continue

        # Try each blocker: remove B, place X at new_X, find B a new home
        moved = False
        for Bbid in blocker_ids:
            if time.monotonic() >= deadline or Bbid not in assignments:
                break
            old_B = _remove_block(Bbid, assignments, bay_placed, bay_schedule,
                                   bay_loads, blocks_data)
            if time.monotonic() >= deadline:
                _insert_block(old_B, bay_placed, bay_schedule, bay_loads,
                               blocks_data, assignments)
                break
            # Place X in the now-partially-cleared state
            if _incr_feasible_insert(prob_info, bays, assignments, Xbid, new_X):
                _insert_block(new_X, bay_placed, bay_schedule, bay_loads,
                               blocks_data, assignments)
                if time.monotonic() >= deadline:
                    _remove_block(Xbid, assignments, bay_placed, bay_schedule,
                                   bay_loads, blocks_data)
                    _insert_block(old_B, bay_placed, bay_schedule, bay_loads,
                                   blocks_data, assignments)
                    break
                # Find B a new placement with X already in place
                new_B = _try_place_block(Bbid, prob_info, bays, bay_placed,
                                          bay_schedule, bay_loads, bay_weights,
                                          w1, w2, w3)
                if new_B is not None and _incr_feasible_insert(
                        prob_info, bays, assignments, Bbid, new_B):
                    _insert_block(new_B, bay_placed, bay_schedule, bay_loads,
                                   blocks_data, assignments)
                    newobj = _compute_objective_approx(prob_info, assignments,
                                                       bay_loads, bay_weights)
                    if newobj < best_obj - 1e-6:
                        best_obj = newobj
                        moved = True
                        break
                    # Revert B's new placement
                    _remove_block(Bbid, assignments, bay_placed, bay_schedule,
                                   bay_loads, blocks_data)
                # Revert X
                _remove_block(Xbid, assignments, bay_placed, bay_schedule,
                               bay_loads, blocks_data)
            # Revert B to original
            _insert_block(old_B, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)

        if not moved:
            _insert_block(old_X, bay_placed, bay_schedule, bay_loads,
                          blocks_data, assignments)


def _bay_rebalance_pass(prob_info: dict, bays: list[Bay],  # noqa: C901 - validated engine pass, refactor deferred until post-competition
                        blocks_data: list[dict], bay_weights: list[float],
                        w1: float, w2: float, w3: float,
                        assignments: dict, bay_placed: list, bay_schedule: list,
                        bay_loads: list, best_obj: float, deadline: float) -> float:
    """
    Reduce Z2 (workload imbalance) and Z3 (preference) by relocating and
    swapping blocks across bays. Two move types, both gated by the incremental
    feasibility checker and accepted only on global-objective improvement:

      RELOCATE: move a single block from its bay to another bay.
      SWAP:     exchange the bays of two blocks (one from a heavy bay, one from
                a lighter bay) — needed when a single move would overshoot.

    Sweeps until no improving move is found or the deadline is hit. Mutates all
    state structures in place; returns the updated best_obj.
    """
    n_bays = len(bays)
    if n_bays < 2:
        return best_obj

    for _sweep in range(60):
        if time.monotonic() >= deadline:
            break
        any_improve = False

        # --- RELOCATION: heaviest-bay blocks first ---
        wl = [bay_weights[j] * bay_loads[j] for j in range(n_bays)]
        block_order = sorted(assignments.keys(),
                             key=lambda bid: -wl[assignments[bid]["bay_id"]])
        for Xbid in block_order:
            if time.monotonic() >= deadline:
                break
            cur_bay = assignments[Xbid]["bay_id"]
            old = _remove_block(Xbid, assignments, bay_placed, bay_schedule,
                                 bay_loads, blocks_data)
            # Target bays: lightest weighted-load first
            target_bays = sorted([j for j in range(n_bays) if j != cur_bay],
                                 key=lambda j: bay_weights[j] * bay_loads[j])
            chosen = None
            for tb in target_bays:
                new = _try_place_block(Xbid, prob_info, bays, bay_placed,
                                       bay_schedule, bay_loads, bay_weights,
                                       w1, w2, w3, restrict_bay=tb)
                if new is None or not _incr_feasible_insert(
                        prob_info, bays, assignments, Xbid, new):
                    continue
                _insert_block(new, bay_placed, bay_schedule, bay_loads,
                              blocks_data, assignments)
                newobj = _compute_objective_approx(prob_info, assignments,
                                                   bay_loads, bay_weights)
                _remove_block(Xbid, assignments, bay_placed, bay_schedule,
                               bay_loads, blocks_data)
                if newobj < best_obj - 1e-6:
                    chosen = new
                    best_obj = newobj
                    break
            if chosen is not None:
                _insert_block(chosen, bay_placed, bay_schedule, bay_loads,
                              blocks_data, assignments)
                any_improve = True
            else:
                _insert_block(old, bay_placed, bay_schedule, bay_loads,
                              blocks_data, assignments)

        if any_improve:
            continue

        # --- SWAP: exchange bays of two blocks (heavy bay <-> lighter bay) ---
        wl = [bay_weights[j] * bay_loads[j] for j in range(n_bays)]
        heavy = max(range(n_bays), key=lambda j: wl[j])
        light = min(range(n_bays), key=lambda j: wl[j])
        if heavy == light:
            break
        heavy_blocks = sorted([b for b, a in assignments.items() if a["bay_id"] == heavy],
                              key=lambda b: -blocks_data[b]["workload"])
        light_blocks = sorted([b for b, a in assignments.items() if a["bay_id"] == light],
                              key=lambda b: blocks_data[b]["workload"])
        swapped = False
        for Abid in heavy_blocks[:25]:
            if time.monotonic() >= deadline:
                break
            for Bbid in light_blocks[:25]:
                if time.monotonic() >= deadline:
                    break
                # Only worth swapping if A heavier than B (moves load heavy->light)
                if blocks_data[Abid]["workload"] <= blocks_data[Bbid]["workload"]:
                    continue
                oldA = _remove_block(Abid, assignments, bay_placed, bay_schedule,
                                      bay_loads, blocks_data)
                oldB = _remove_block(Bbid, assignments, bay_placed, bay_schedule,
                                      bay_loads, blocks_data)
                newA = _try_place_block(Abid, prob_info, bays, bay_placed,
                                        bay_schedule, bay_loads, bay_weights,
                                        w1, w2, w3, restrict_bay=light)
                ok = False
                if newA is not None and _incr_feasible_insert(
                        prob_info, bays, assignments, Abid, newA):
                    _insert_block(newA, bay_placed, bay_schedule, bay_loads,
                                  blocks_data, assignments)
                    newB = _try_place_block(Bbid, prob_info, bays, bay_placed,
                                            bay_schedule, bay_loads, bay_weights,
                                            w1, w2, w3, restrict_bay=heavy)
                    if newB is not None and _incr_feasible_insert(
                            prob_info, bays, assignments, Bbid, newB):
                        _insert_block(newB, bay_placed, bay_schedule, bay_loads,
                                      blocks_data, assignments)
                        newobj = _compute_objective_approx(prob_info, assignments,
                                                           bay_loads, bay_weights)
                        if newobj < best_obj - 1e-6:
                            best_obj = newobj
                            swapped = True
                            ok = True
                        else:
                            _remove_block(Bbid, assignments, bay_placed,
                                           bay_schedule, bay_loads, blocks_data)
                    if not ok:
                        _remove_block(Abid, assignments, bay_placed, bay_schedule,
                                       bay_loads, blocks_data)
                if not ok:
                    _insert_block(oldA, bay_placed, bay_schedule, bay_loads,
                                  blocks_data, assignments)
                    _insert_block(oldB, bay_placed, bay_schedule, bay_loads,
                                  blocks_data, assignments)
                else:
                    break
            if swapped:
                break
        if not swapped:
            break

    return best_obj

# ---------------------------------------------------------------------------
# Trivial feasible fallback (guaranteed feasible, built in O(n))
# ---------------------------------------------------------------------------

def _trivial_feasible(prob_info: dict) -> dict:
    """
    Build a guaranteed-feasible solution with no search, in O(n_blocks).

    Every block is given its OWN time window with no temporal overlap with any
    other block (a global sequential schedule). Since at most one block is ever
    present, there are no spatial collisions and no crane conflicts -- all five
    feasibility stages pass trivially. The objective (heavy tardiness) is poor,
    but a feasible solution scores positively whereas infeasible/timeout = -1.

    This is the ultimate safety net: returned only if baseline + engine can't
    finish within the time limit (e.g. a large instance handed a short budget,
    where baseline's un-guarded Phase-1 placement would otherwise overrun).
    """
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    assignments = {}
    cursor = 0
    order = sorted(range(len(blocks_data)),
                   key=lambda i: blocks_data[i]["release_time"])
    for bid in order:
        bd = blocks_data[bid]
        placed = None
        for j, bay in enumerate(bays):
            for oi in range(len(bd["shape"])):
                lx, ly, hx, hy = bg._block_bbox(bd, oi)
                x = math.ceil(-lx - 1e-9)
                y = math.ceil(-ly - 1e-9)
                if x + hx <= bay.width + 1e-9 and y + hy <= bay.height + 1e-9:
                    placed = (j, oi, int(x), int(y))
                    break
            if placed:
                break
        if placed is None:           # block fits nowhere cleanly (unsolvable); best effort
            placed = (0, 0, 0, 0)
        j, oi, x, y = placed
        entry = max(int(bd["release_time"]), cursor)
        exit_t = entry + max(int(bd["processing_time"]), 1)
        cursor = exit_t
        assignments[bid] = {"block_id": bid, "bay_id": j, "x": x, "y": y,
                            "orient_idx": oi, "entry": entry, "exit": exit_t}
    return {"operations": _build_operations(assignments)}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def algorithm(prob_info: dict, timelimit: float) -> dict:
    t_start = time.monotonic()

    # ---- Ultimate safety net: an instant feasible solution, always returnable.
    # best_box[0] always holds the best FEASIBLE solution found so far.
    try:
        fallback = _trivial_feasible(prob_info)
    except Exception:
        fallback = {"operations": {}}
    best_box: list[dict] = [fallback]

    # ---- Hard wall-clock alarm: guarantees we never exceed the time limit,
    # even if baseline's un-guarded Phase-1 placement runs long. Fires strictly
    # AFTER the engine's own deadline (timelimit-2), so it only catches true
    # overruns. SIGALRM is Unix + main-thread only; degrade gracefully if absent.
    armed = False
    old_handler = None
    try:
        old_handler = signal.signal(signal.SIGALRM, _alarm_handler)
        alarm_delay = timelimit - 1.0 - (time.monotonic() - t_start)
        signal.setitimer(signal.ITIMER_REAL, max(alarm_delay, 0.1))
        armed = True
    except (ValueError, OSError, AttributeError):
        armed = False  # not main thread / unsupported -> rely on internal deadlines

    try:
        _algorithm_inner(prob_info, timelimit, t_start, best_box)
    except _Timeout:
        print("[Alg] Hard deadline hit -- returning best feasible found.")
    except Exception as e:
        print(f"[Alg] EXCEPTION: {e} -- returning best feasible found.")
    finally:
        if armed:
            try:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old_handler)
            except Exception:
                pass

    return best_box[0]


def _algorithm_inner(prob_info: dict, timelimit: float, t_start: float,
                     best_box: list) -> dict:
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]

    blocks_data = prob_info["blocks"]
    bays_data   = prob_info["bays"]
    bays        = [Bay.from_dict(d, i) for i, d in enumerate(bays_data)]
    bay_weights = _bay_weights(bays_data)

    # -----------------------------------------------------------------------
    # Phase 1: Baseline greedy, capped at 60% of the budget.
    # Baseline returns early when it converges (so fast instances are unaffected),
    # but otherwise its repair loop runs to ~98% of whatever budget it gets,
    # starving the engine. Capping at 60% reserves ~40% for the engine. With the
    # current fast engine (zero-contribution skip + reinsertion<->make-room
    # alternation), a capped baseline is STRICTLY better than full across a clean
    # A/B (prob_9 @180s: 1.03M full -> 151k capped; prob_11 @180s: 605k -> 420k;
    # prob_11 @120s: 2.09M -> 1.96M). The engine recovers from the weaker base and
    # exploits the freed time. Short-budget overruns on huge instances are caught
    # by the hard alarm; feasibility by the targeted repair / trivial fallback.
    # -----------------------------------------------------------------------
    t_greedy_start = time.monotonic()
    greedy_budget  = 0.60 * timelimit - (t_greedy_start - t_start)
    # Construction runs uncapped until _ENTRY_RESERVE seconds before the hard
    # deadline, then caps entry times so even a 250-block build finishes in time
    # with room left for repair + engine. Ample budgets clear construction before
    # this and stay uncapped (no regression); only too-short budgets ever cap.
    construct_deadline = t_start + timelimit - _ENTRY_RESERVE
    print(f"[Alg] Phase 1: baseline greedy (budget={greedy_budget:.1f}s) ...")
    sol = _run_baseline(prob_info, greedy_budget, construct_deadline)
    r   = check_feasibility(prob_info, sol)

    if not r["feasible"]:
        # Targeted repair: baseline can leave a few blocks out-of-bounds or
        # crane-blocked (e.g. dense prob_20). Our _try_place_block guarantees
        # in-bounds + crane-checked placement, so re-placing the violating
        # blocks iteratively reaches feasibility fast (seconds), where the
        # baseline's own repair could not. This rescues -1 (infeasible) scores.
        print(f"[Alg] Baseline infeasible (stage={r['stage']}, "
              f"{len(r['violations'])} violations); running targeted repair ...")
        repair_deadline = t_start + timelimit - 2.0
        try:
            assignments, bay_placed, bay_schedule, bay_loads = _parse_solution(
                prob_info, sol)
            if _repair_to_feasible(prob_info, bays, blocks_data, bay_weights,
                                   w1, w2, w3, assignments, bay_placed,
                                   bay_schedule, bay_loads, repair_deadline):
                sol = {"operations": _build_operations(assignments)}
                r = check_feasibility(prob_info, sol)
                print(f"[Alg] Targeted repair succeeded: feasible, obj={r['objective']:.2f}")
        except Exception as e:
            print(f"[Alg] Targeted repair error: {e}")

    if not r["feasible"]:
        # Last resort: baseline's own simple-repair mode if time remains.
        remain = timelimit - (time.monotonic() - t_start)
        if remain > 0.5 * timelimit:
            print(f"[Alg] Still infeasible; trying baseline simple repair (remain={remain:.1f}s) ...")
            sol2 = bg.greedyalgorithm(prob_info, max(remain - 2.0, 2.0),
                                       repair_mode="simple")
            r2 = check_feasibility(prob_info, sol2)
            if r2["feasible"]:
                sol, r = sol2, r2

    if not r["feasible"]:
        # Keep the trivial feasible fallback already in best_box (better than an
        # infeasible solution). Nothing more we can do here.
        print("[Alg] Could not reach feasibility -- keeping trivial fallback.")
        return best_box[0]

    best_sol = sol
    best_box[0] = best_sol  # feasible milestone: safe to return on timeout
    best_obj = r["objective"]
    baseline_cost = time.monotonic() - t_greedy_start
    print(f"[Alg] Baseline: obj={best_obj:.2f}  "
          f"(Z1={r['obj1']:.1f} Z2={r['obj2']:.1f} Z3={r['obj3']:.1f})  "
          f"elapsed={time.monotonic()-t_start:.1f}s")

    # -----------------------------------------------------------------------
    # Phase 1.5: Gurobi conflict-minimizing bay assignment (if available + time).
    # Spreads crane-contention across bays before the engine runs, giving it a
    # structurally better starting point. Budget capped at OGC_GUROBI_T seconds
    # (default 10), leaving enough for the engine to exploit the new assignment.
    # -----------------------------------------------------------------------
    engine_deadline = t_start + timelimit - 2.0
    best_sol, best_obj = _phase_gurobi(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        best_sol, best_obj, best_box, engine_deadline)

    # -----------------------------------------------------------------------
    # Phase 2: Incremental-checked reinsertion engine (the main improvement loop)
    # Runs until 2s before timelimit to leave room for the final full check.
    # -----------------------------------------------------------------------
    t_rem = engine_deadline - time.monotonic()
    if t_rem < 3.0:
        print(f"[Alg] No time for engine ({t_rem:.1f}s) -- returning baseline.")
        return best_sol

    print(f"[Alg] Phase 2: reinsertion engine ({t_rem:.1f}s budget) ...")
    assignments, bay_placed, bay_schedule, bay_loads = _parse_solution(
        prob_info, best_sol)
    cand_sol, cand_obj = _reinsertion_engine(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        assignments, bay_placed, bay_schedule, bay_loads,
        best_obj, engine_deadline)

    # -----------------------------------------------------------------------
    # Phase 3: Full feasibility gate — adopt engine result only if better
    # -----------------------------------------------------------------------
    rc = check_feasibility(prob_info, cand_sol)
    if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
        best_sol = cand_sol
        best_obj = rc["objective"]
        best_box[0] = best_sol  # feasible improvement: update returnable best
        print(f"[Alg] Engine accepted: obj={best_obj:.2f}  "
              f"(Z1={rc['obj1']:.1f} Z2={rc['obj2']:.1f} Z3={rc['obj3']:.1f})")
    else:
        status = "infeasible" if not rc["feasible"] else f"no improvement ({rc['objective']:.2f})"
        print(f"[Alg] Engine rejected ({status}) -- keeping baseline.")

    # -----------------------------------------------------------------------
    # Phase 4: start-diversification restarts (conservative-slot second start,
    # then shakes) on whatever budget the engine left unused. Improvement-or-noop.
    # -----------------------------------------------------------------------
    best_sol, best_obj = _phase_restarts(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        best_sol, best_obj, best_box, baseline_cost, engine_deadline)

    elapsed = time.monotonic() - t_start
    print(f"[Alg] Done  obj={best_obj:.2f}  elapsed={elapsed:.2f}s")
    return best_sol
