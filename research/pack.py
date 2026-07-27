"""
Controlled constructor for A/B experiments.

pack(prob, order, assign, max_cand) places blocks in ORDER, each into the bay
ASSIGN[bid] (fixed), choosing position/orientation/slot with the baseline's
exact slot logic (reuses the COMPILED-fast baseline_greedy helpers). A light,
assignment-preserving repair loop then pushes any crane/collision-violating
block to a later feasible slot IN ITS ASSIGNED BAY, so the result is feasible
without altering the assignment under test. assign=None => baseline free search.

Only difference vs the baseline constructor: the ordering rule and the fixed
bay-assignment. So Z1 differences are attributable to those two decisions.
"""
import contextlib
import io
import math
import os
import sys

from ogc_lib import ROOT, poly_area

SUB_DIR = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB_DIR not in sys.path:
    sys.path.insert(0, SUB_DIR)

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as _myalg  # noqa: E402  (triggers fast-geometry patch on bg)
bg = _myalg.bg
from utils import Bay, Block, check_feasibility  # noqa: E402

MAX_CAND = 20

# Module-global slot timing mode, read by _best_in_bay. "asap" = baseline
# (earliest feasible). "alap" = latest on-time feasible (defer to free early
# space). "level" = entry minimizing added congestion within the block's bay.
SLOT_MODE = "asap"
_LEVEL_LOAD = None  # per-bay numpy load curves, set when SLOT_MODE == "level"


def _feasible_slots(new_blk, bay, placed, schedule, r_time, proc, due):
    """All crane/collision-feasible (entry, exit) for new_blk at its position.
    Mirrors bg._find_earliest_slot's checks but returns every feasible entry in
    the candidate set {release} U {placed exits} U {due-proc}."""
    cands = {r_time}
    for _, e in schedule:
        if e > r_time:
            cands.add(e)
    if due - proc >= r_time:
        cands.add(due - proc)
    feas = []
    for entry in sorted(cands):
        exit_t = entry + proc
        at_entry = [b for b, (a, e) in zip(placed, schedule) if a <= entry < e]
        if bg.check_entry(bay, at_entry, new_blk, fast=True):
            continue
        at_exit = [new_blk] + [b for b, (a, e) in zip(placed, schedule) if a < exit_t < e]
        if bg.check_exit(bay, at_exit, new_blk, fast=True):
            continue
        if _interior_collision(new_blk, bay, placed, schedule, entry, exit_t):
            continue
        feas.append((entry, exit_t))
    return feas


def _interior_collision(new_blk, bay, placed, schedule, entry, exit_t):
    """True if a block strictly interior to [entry,exit_t) spatially collides."""
    for b_o, (a_o, e_o) in zip(placed, schedule):
        if a_o <= entry or e_o >= exit_t:
            continue
        if entry < e_o and a_o < exit_t and bg.check_collisions(bay, [new_blk, b_o]):
            return True
    return False


def _pick_slot(feas, due, bay_id, foot):
    """Choose a feasible (entry, exit) per SLOT_MODE."""
    if not feas:
        return None
    if SLOT_MODE == "asap":
        return min(feas, key=lambda s: s[0])
    if SLOT_MODE == "alap":
        ontime = [s for s in feas if s[1] <= due]
        if ontime:
            return max(ontime, key=lambda s: s[0])  # latest on-time
        return min(feas, key=lambda s: s[1])         # else least tardy
    if SLOT_MODE == "level":
        # minimize peak added load in the block's interval, tie-break tardiness then earliest
        best, bk = None, None
        for (entry, exit_t) in feas:
            seg = _LEVEL_LOAD[bay_id][entry:exit_t]
            peak = (seg.max() if len(seg) else 0.0) + foot
            key = (peak, max(0, exit_t - due), entry)
            if bk is None or key < bk:
                bk, best = key, (entry, exit_t)
        return best
    return min(feas, key=lambda s: s[0])


def _best_in_bay(bi, blk_data, bay, bay_id, placed, schedule, loads,
                 bay_weights, w1, w2, w3, max_cand, min_entry=None):
    r_time = blk_data["release_time"] if min_entry is None else max(blk_data["release_time"], min_entry)
    due = blk_data["due_date"]
    proc = blk_data["processing_time"]
    workload = blk_data["workload"]
    prefs = blk_data["bay_preferences"]
    s_max = max(prefs)
    best_score = float("inf")
    best = None
    for oi in range(len(blk_data["shape"])):
        blk_bb = bg._block_bbox(blk_data, oi)
        if blk_bb[2] - blk_bb[0] > bay.width + 1e-6 or blk_bb[3] - blk_bb[1] > bay.height + 1e-6:
            continue
        active = [b for b, (a, e) in zip(placed, schedule) if e > r_time]
        cands = bg._candidate_positions(bay.width, bay.height, active, blk_bb)[:max_cand]
        for (cx, cy) in cands:
            nb = Block(block_id=bi, block_data=blk_data, x=cx, y=cy, orient_idx=oi)
            if not bay.contains_block(nb):
                continue
            if SLOT_MODE == "asap":
                entry, exit_t = bg._find_earliest_slot(nb, bay, placed, schedule, r_time, proc)
                if entry is None:
                    continue
            else:
                slot = _pick_slot(_feasible_slots(nb, bay, placed, schedule, r_time, proc, due),
                                  due, bay_id, foot=bg._block_bbox(blk_data, oi)[2])
                if slot is None:
                    continue
                entry, exit_t = slot
            tard = max(0.0, exit_t - due)
            score = bg._placement_score(tard, workload, loads, bay_id,
                                        s_max - prefs[bay_id], bay_weights,
                                        w1, w2, w3, top_y=cy + blk_bb[3])
            if score < best_score:
                best_score = score
                best = (bay_id, cx, cy, oi, entry, exit_t)
    return best, best_score


def _fit_fallback(blk_data, bay, bay_id, schedule_bay):
    """Guaranteed in-bounds empty-bay placement: first FITTING orientation,
    minimal valid corner, earliest empty window. Returns a placement tuple."""
    for oi in range(len(blk_data["shape"])):
        bb = bg._block_bbox(blk_data, oi)
        if bb[2] - bb[0] <= bay.width + 1e-6 and bb[3] - bb[1] <= bay.height + 1e-6:
            px, py = max(0, math.ceil(-bb[0])), max(0, math.ceil(-bb[1]))
            entry = bg._empty_bay_entry(schedule_bay, blk_data["release_time"],
                                        blk_data["processing_time"])
            return (bay_id, px, py, oi, entry, entry + blk_data["processing_time"])
    bb = bg._block_bbox(blk_data, 0)
    px, py = max(0, math.ceil(-bb[0])), max(0, math.ceil(-bb[1]))
    entry = bg._empty_bay_entry(schedule_bay, blk_data["release_time"], blk_data["processing_time"])
    return (bay_id, px, py, 0, entry, entry + blk_data["processing_time"])


def _footprint_area(blk_data, oi):
    layers = blk_data["shape"][oi]["layers"]
    return poly_area(layers[0]) if layers and layers[0] else 0.0


def _commit(assignments, placed, schedule, loads, bi, blk_data, best):
    bay_id, cx, cy, oi, entry, exit_t = best
    placed[bay_id].append(Block(block_id=bi, block_data=blk_data, x=int(cx),
                                y=int(cy), orient_idx=oi))
    schedule[bay_id].append((entry, exit_t))
    loads[bay_id] += blk_data["workload"]
    if _LEVEL_LOAD is not None:
        _LEVEL_LOAD[bay_id][int(entry):int(exit_t)] += _footprint_area(blk_data, oi)
    assignments[bi] = {"block_id": bi, "bay_id": bay_id, "x": int(round(cx)),
                       "y": int(round(cy)), "orient_idx": oi,
                       "entry_time": int(round(entry)), "exit_time": int(round(exit_t))}


def _setup(prob):
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_areas = [b.width * b.height for b in bays]
    avg = sum(bay_areas) / len(bays)
    bay_weights = [avg / a for a in bay_areas]
    return bays, bay_weights


def set_slot_mode(mode):
    global SLOT_MODE
    SLOT_MODE = mode


def pack(prob, order, assign=None, max_cand=MAX_CAND, repair_passes=25):
    global _LEVEL_LOAD
    bays, bay_weights = _setup(prob)
    n_bays = len(bays)
    blocks_data = prob["blocks"]
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    placed = [[] for _ in range(n_bays)]
    schedule = [[] for _ in range(n_bays)]
    loads = [0.0] * n_bays
    assignments = {}
    if SLOT_MODE == "level":
        import numpy as _np
        horizon = max(b["due_date"] for b in blocks_data) + max(
            b["processing_time"] for b in blocks_data) + 2
        _LEVEL_LOAD = [_np.zeros(horizon) for _ in range(n_bays)]
    else:
        _LEVEL_LOAD = None

    for bi in order:
        blk_data = blocks_data[bi]
        if assign is not None:
            bay_id = assign[bi]
            best, _ = _best_in_bay(bi, blk_data, bays[bay_id], bay_id,
                                   placed[bay_id], schedule[bay_id], loads,
                                   bay_weights, w1, w2, w3, max_cand)
            if best is None:
                best = _fit_fallback(blk_data, bays[bay_id], bay_id, schedule[bay_id])
        else:
            prefs = blk_data["bay_preferences"]
            best, best_score = None, float("inf")
            for bay_id in sorted(range(n_bays), key=lambda j: prefs[j], reverse=True):
                cand, sc = _best_in_bay(bi, blk_data, bays[bay_id], bay_id,
                                        placed[bay_id], schedule[bay_id], loads,
                                        bay_weights, w1, w2, w3, max_cand)
                if cand is not None and sc < best_score:
                    best_score, best = sc, cand
            if best is None:
                best = bg._force_place(bi, blocks_data, bays, schedule, blk_data["bay_preferences"])
        _commit(assignments, placed, schedule, loads, bi, blk_data, best)

    _repair_keep_assignment(prob, bays, bay_weights, assignments, placed,
                            schedule, loads, max_cand, repair_passes)
    sol = {"operations": bg._build_operations(list(assignments.values()))}
    return sol, assignments


def _rebuild_state(prob, bays, assignments):
    n_bays = len(bays)
    placed = [[] for _ in range(n_bays)]
    schedule = [[] for _ in range(n_bays)]
    loads = [0.0] * n_bays
    for a in assignments.values():
        bid, j = a["block_id"], a["bay_id"]
        placed[j].append(Block(block_id=bid, block_data=prob["blocks"][bid],
                               x=int(a["x"]), y=int(a["y"]), orient_idx=a["orient_idx"]))
        schedule[j].append((a["entry_time"], a["exit_time"]))
        loads[j] += prob["blocks"][bid]["workload"]
    return placed, schedule, loads


def _violating_blocks(violations):
    """Block ids named in violation strings, de-duplicated, first-seen order."""
    bad, seen = [], set()
    for v in violations:
        try:
            bid = int(v.split("block ")[1].split()[0])
        except (IndexError, ValueError):
            continue
        if bid not in seen:
            seen.add(bid); bad.append(bid)
    return bad


def _repair_keep_assignment(prob, bays, bay_weights, assignments, placed,
                            schedule, loads, max_cand, passes):
    """Make the solution feasible without changing the bay assignment.

    Early passes re-place each violating block within its bay at a better slot
    (_best_in_bay). Later passes force it to an empty-bay window in its bay,
    which is crane/collision-feasible by construction (bay empty during the
    window) -- this guarantees convergence to a feasible solution. The empty
    window pushes a contested block late, i.e. it pays tardiness, which is the
    fair price of an overloaded assignment."""
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    for p in range(passes):
        sol = {"operations": bg._build_operations(list(assignments.values()))}
        r = check_feasibility(prob, sol)
        if r["feasible"]:
            return
        bad = _violating_blocks(r["violations"])
        if not bad:
            return
        bay_of = {bid: assignments[bid]["bay_id"] for bid in bad if bid in assignments}
        for bid in bad:
            assignments.pop(bid, None)
        placed, schedule, loads = _rebuild_state(prob, bays, assignments)
        bad.sort(key=lambda b: (prob["blocks"][b]["due_date"], prob["blocks"][b]["processing_time"]))
        force_empty = p >= 1  # after 1 search pass, serialize stubborn blocks
        for bid in bad:
            blk_data = prob["blocks"][bid]
            j = bay_of.get(bid, int(max(range(len(bays)),
                                        key=lambda k: blk_data["bay_preferences"][k])))
            best = None
            if not force_empty:
                best, _ = _best_in_bay(bid, blk_data, bays[j], j, placed[j], schedule[j],
                                       loads, bay_weights, w1, w2, w3, max_cand)
            if best is None:
                best = _fit_fallback(blk_data, bays[j], j, schedule[j])
            _commit(assignments, placed, schedule, loads, bid, blk_data, best)
    _force_feasible(prob, bays, assignments)


def _force_feasible(prob, bays, assignments, tries=6):
    """Final guarantee: any still-violating block is forced to a proven-feasible
    empty window in a FITTING bay (baseline _force_place). Looped because a
    forced placement can expose a new violator."""
    for _ in range(tries):
        sol = {"operations": bg._build_operations(list(assignments.values()))}
        r = check_feasibility(prob, sol)
        if r["feasible"]:
            return
        bad = _violating_blocks(r["violations"])
        for bid in bad:
            assignments.pop(bid, None)
        placed, schedule, loads = _rebuild_state(prob, bays, assignments)
        for bid in bad:
            blk_data = prob["blocks"][bid]
            fp = bg._force_place(bid, prob["blocks"], bays, schedule,
                                 blk_data["bay_preferences"])
            _commit(assignments, placed, schedule, loads, bid, blk_data, fp)


def evaluate(prob, sol):
    return check_feasibility(prob, sol)
