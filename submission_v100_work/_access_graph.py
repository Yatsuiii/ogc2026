"""From-empty, access-aware constructive beam search.

This is deliberately not a v95 phase and does not consume an incumbent.  It keeps
multiple partial schedules while constructing a solution from the instance alone.  Each
step exposes a dynamic frontier -- the block-order urgency ranking's next FRONTIER
candidates from whatever each beam state still has left to place -- and every state
branches over CHOOSE of them (not a fixed pre-ordered batch), each combined with its own
placement options.  A dedicated strict-EDD lineage is advanced every step and force-kept
in the beam so dynamic ordering can never erase the validated EDD baseline entirely.  Beam
ranking includes exact cost already committed plus forward placement probes for the next
urgent blocks, so a cheap placement that destroys future crane access is exposed before
the search collapses to one path.

The v95 package is imported only for its validated geometry, compiled slot scanner,
state mutation helpers, and authoritative final checker.

Usage:
    python dev/access_graph_beam.py INSTANCE_JSON BUDGET_SECONDS OUTPUT_JSON

Useful environment knobs:
    AG_BEAM=8 AG_FRONTIER=10 AG_CHOOSE=2 AG_MACRO=3 AG_PLACE_BRANCH=3
    AG_LOOKAHEAD=3 AG_ORDER=edd AG_STATIC_GRID=1 AG_LIMIT=0 AG_LOG=1
    AG_PORTFOLIO=1 AG_POLISH_CAP=60 AG_FUSED_TOPK=0

AG_PORTFOLIO=1 (the default) runs a keep-best progressive-widening portfolio that consumes
the WHOLE budget: repeated construct+polish passes at ever wider search parameters (the
schedule starts at the validated small configuration and widens beam/lookahead/branching
each rung), keeping the best checker-feasible polished result across all passes.  In that
mode the single-pass width and order knobs above are ignored (the schedule owns them);
AG_STATIC_GRID, AG_POLISH, AG_LIMIT, AG_LOG still apply. AG_PORTFOLIO=0 restores the old
single-pass behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
import math
import os
import sys
import time


ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, Block  # noqa: E402


BEAM = max(1, int(os.environ.get("AG_BEAM", "8")))
FRONTIER = max(1, int(os.environ.get("AG_FRONTIER", "10")))
CHOOSE = max(1, int(os.environ.get("AG_CHOOSE", "2")))
MACRO = max(1, int(os.environ.get("AG_MACRO", "3")))
PLACE_BRANCH = max(1, int(os.environ.get("AG_PLACE_BRANCH", "3")))
LOOKAHEAD = max(0, int(os.environ.get("AG_LOOKAHEAD", "3")))
ORDER_MODE = os.environ.get("AG_ORDER", "edd")
STATIC_GRID = os.environ.get("AG_STATIC_GRID", "1") == "1"
POLISH = os.environ.get("AG_POLISH", "1") == "1"
LIMIT = max(0, int(os.environ.get("AG_LIMIT", "0")))
LOG = os.environ.get("AG_LOG", "1") == "1"
PORTFOLIO = os.environ.get("AG_PORTFOLIO", "1") == "1"
POLISH_CAP = float(os.environ.get("AG_POLISH_CAP", "60"))
ROLLOUT = os.environ.get("AG_ROLLOUT", "1") == "1"
SETTLE_RESERVE = float(os.environ.get("AG_SETTLE", "60"))
FUSED = os.environ.get("AG_FUSED", "1") == "1"
FUSED_EXPAND = os.environ.get("AG_FUSED_EXPAND", "0") == "1"
FUSED_TOPK = os.environ.get("AG_FUSED_TOPK", "0") == "1"


def _load_access_scan():
    """Load the development access-only ranked scanner when explicitly requested."""
    path = os.environ.get("OGC_ACCESS_SCAN_SO")
    if not path:
        return None
    try:
        spec = importlib.util.spec_from_file_location("_accessscan", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:  # noqa: BLE001 -- opt-in accelerator, Python remains authoritative
        return None


_access_scan = _load_access_scan()
_scan_ranked = getattr(_access_scan, "scan_ranked", None)
NATIVE_TOPK = os.environ.get("AG_NATIVE_TOPK", "0") == "1" and _scan_ranked is not None


@dataclass(slots=True)
class State:
    assignments: dict[int, dict]
    placed: list[list[Block]]
    schedules: list[list[tuple[int, int]]]
    loads: list[float]
    primary_cost: float
    order: tuple[int, ...]
    remaining: frozenset[int]

    def clone(self) -> "State":
        return State(
            dict(self.assignments),
            [x.copy() for x in self.placed],
            [x.copy() for x in self.schedules],
            self.loads.copy(),
            self.primary_cost,
            self.order,
            self.remaining,
        )


def _z2(loads: list[float], bay_weights: list[float]) -> float:
    weighted = [u * load for u, load in zip(bay_weights, loads)]
    return max(weighted, default=0.0) - min(weighted, default=0.0)


def _partial_objective(state: State, bay_weights: list[float], w2: float) -> float:
    return state.primary_cost + w2 * _z2(state.loads, bay_weights)


def _difficulty(prob: dict, bays: list[Bay], bid: int) -> tuple:
    bd = prob["blocks"][bid]
    fitting = 0
    tightness = 0.0
    for bay in bays:
        fits_here = False
        for oi in range(len(bd["shape"])):
            x0, y0, x1, y1 = bg._block_bbox(bd, oi)
            if (math.ceil(-x0) <= math.floor(bay.width - x1)
                    and math.ceil(-y0) <= math.floor(bay.height - y1)):
                fitting += 1
                fits_here = True
                tightness = max(tightness, (x1 - x0) * (y1 - y0)
                                / max(1.0, bay.width * bay.height))
        if fits_here:
            tightness += 0.01
    slack = bd["due_date"] - bd["release_time"] - bd["processing_time"]
    return (bd["due_date"], slack, max(1, fitting), -tightness,
            -bd["processing_time"], bid)


def _construction_order(prob: dict, bays: list[Bay]) -> list[int]:
    if ORDER_MODE == "edd":
        return sorted(
            range(len(prob["blocks"])),
            key=lambda b: (prob["blocks"][b]["due_date"],
                           prob["blocks"][b]["processing_time"], b),
        )
    if ORDER_MODE == "slack":
        return sorted(
            range(len(prob["blocks"])),
            key=lambda b: (prob["blocks"][b]["due_date"]
                           - prob["blocks"][b]["release_time"]
                           - prob["blocks"][b]["processing_time"],
                           prob["blocks"][b]["due_date"], b),
        )
    return sorted(range(len(prob["blocks"])), key=lambda b: _difficulty(prob, bays, b))


def _static_positions(bay: Bay, bbox: tuple) -> list[tuple[int, int]]:
    if not STATIC_GRID:
        return []
    x0, y0, x1, y1 = bbox
    xmin = math.ceil(-x0)
    ymin = math.ceil(-y0)
    xmax = math.floor(bay.width - x1)
    ymax = math.floor(bay.height - y1)
    if xmin > xmax or ymin > ymax:
        return []

    def marks(lo: int, hi: int) -> list[int]:
        span = hi - lo
        return sorted({lo, hi, lo + span // 3, lo + span // 2,
                       lo + (2 * span) // 3})

    xs, ys = marks(xmin, xmax), marks(ymin, ymax)
    points = {(x, y) for x in xs for y in (ys[0], ys[-1])}
    points.update((x, y) for y in ys for x in (xs[0], xs[-1]))
    points.add((xs[len(xs) // 2], ys[len(ys) // 2]))
    return sorted(points)


def _slot_at_candidates(state: State, prob: dict, bays: list[Bay], bid: int,
                        bay_id: int, oi: int, candidates: list[tuple[int, int]],
                        bay_weights: list[float], w1: float, w2: float,
                        w3: float) -> list[tuple[float, dict]]:
    bd = prob["blocks"][bid]
    bay = bays[bay_id]
    bb = bg._block_bbox(bd, oi)
    rel = bd["release_time"]
    proc = bd["processing_time"]
    due = bd["due_date"]
    pref_penalty = max(bd["bay_preferences"]) - bd["bay_preferences"][bay_id]
    new_loads = state.loads.copy()
    new_loads[bay_id] += bd["workload"]
    z2 = _z2(new_loads, bay_weights)
    out: list[tuple[float, dict]] = []

    base = M._base_pack(bid, bd, oi) if M._fs_find_at is not None else None
    if base is not None:
        try:
            packed = [b._cslot for b in state.placed[bay_id]]
        except AttributeError:
            packed = [M._cslot_pack(b) for b in state.placed[bay_id]]
    else:
        packed = None

    for px, py in candidates:
        if not (px + bb[0] >= 0 and py + bb[1] >= 0
                and px + bb[2] <= bay.width and py + bb[3] <= bay.height):
            continue
        slot = None
        c_failed = False
        if base is not None:
            try:
                slot = M._fs_find_at(packed, state.schedules[bay_id], base,
                                     px, py, rel, proc)
            except Exception:  # noqa: BLE001 - replay this candidate through Python
                c_failed = True
        if base is None or c_failed:
            blk = Block(bid, bd, px, py, oi)
            if not bay.contains_block(blk):
                continue
            slot = bg._find_earliest_slot(
                blk, bay, state.placed[bay_id], state.schedules[bay_id], rel, proc)
        if slot is None or slot[0] is None:
            continue
        entry, exit_t = int(slot[0]), int(slot[1])
        assignment = {
            "block_id": bid,
            "bay_id": bay_id,
            "x": int(px),
            "y": int(py),
            "orient_idx": oi,
            "entry": entry,
            "exit": exit_t,
        }
        score = (w1 * max(0, exit_t - due) + w2 * z2 + w3 * pref_penalty
                 + 1e-4 * (py + bb[3]))
        out.append((score, assignment))
    return out


def _fallback_options(state: State, prob: dict, bays: list[Bay], bid: int,
                      bay_weights: list[float], w1: float, w2: float,
                      w3: float) -> list[tuple[float, dict]]:
    bd = prob["blocks"][bid]
    result = []
    for j, bay in enumerate(bays):
        entry = max(int(bd["release_time"]),
                    max((int(e) for _a, e in state.schedules[j]), default=0))
        for oi in range(len(bd["shape"])):
            x0, y0, x1, y1 = bg._block_bbox(bd, oi)
            px, py = math.ceil(-x0), math.ceil(-y0)
            if px + x1 > bay.width or py + y1 > bay.height:
                continue
            a = {"block_id": bid, "bay_id": j, "x": px, "y": py,
                 "orient_idx": oi, "entry": entry,
                 "exit": entry + int(bd["processing_time"])}
            if not M._incr_feasible_insert(prob, bays, state.assignments, bid, a):
                continue
            loads = state.loads.copy()
            loads[j] += bd["workload"]
            pref = max(bd["bay_preferences"]) - bd["bay_preferences"][j]
            score = (w1 * max(0, a["exit"] - bd["due_date"])
                     + w2 * _z2(loads, bay_weights) + w3 * pref)
            result.append((score, a))
            break
    return sorted(result, key=lambda item: item[0])


def _placement_options_fused(state: State, prob: dict, bays: list[Bay], bid: int,
                             bay_weights: list[float], w1: float, w2: float,
                             w3: float, cap: int,
                             exact_topk: bool = False) -> list[tuple[float, dict]]:
    """One fused C scan per (bay, orientation) via the engine's validated
    `M._scan_candidates` batch kernel, replacing the per-position `find_slot_at`
    crossings that dominate the profile (7.3M calls, ~47% of a rung-1 pass, plus the
    Python position loop around them).  Candidate positions still come from blocks
    ACTIVE at the target's release (the construction-semantics fix); the slot search
    still runs against the full bay state. In exact_topk mode it repeatedly removes the
    current combo winner and rescans until that combo has supplied `cap` checker-feasible
    options. Since the global top-k can contain at most k options from one combo, this
    reproduces the unfused candidate set while avoiding per-position Python slot calls.

    Without exact_topk it retains the older experimental behavior: at most one option per
    combo, forcing cap>1 alternatives to differ in bay or orientation."""
    bd = prob["blocks"][bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    workload, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    combo_best: list[tuple[float, int, int, dict]] = []
    combo_order = 0
    for j, bay in enumerate(bays):
        active = [
            block for block, (_entry, exit_t)
            in zip(state.placed[j], state.schedules[j])
            if exit_t > rel
        ]
        aabbs = [b.bounding_rect() for b in active]
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            if (math.ceil(-bb[0]) > math.floor(bay.width - bb[2])
                    or math.ceil(-bb[1]) > math.floor(bay.height - bb[3])):
                continue
            positions = M._gen_candidates(bay, active, aabbs, bb)
            positions = list(dict.fromkeys(positions + _static_positions(bay, bb)))
            rank = {pos: idx for idx, pos in enumerate(positions)}
            remaining = positions
            combo_accepted = 0
            combo_cap = cap if exact_topk else 1
            while remaining and combo_accepted < combo_cap:
                _score, assign = M._scan_candidates(
                    remaining, bid, bd, j, oi, bb, bay, state.placed[j],
                    state.schedules[j], rel, proc, due, workload, smax - prefs[j],
                    state.loads, bay_weights, w1, w2, w3, float("inf"), None)
                if assign is None:
                    break
                selected = (assign["x"], assign["y"])
                remaining = [pos for pos in remaining if pos != selected]
                if M._incr_feasible_insert(prob, bays, state.assignments, bid, assign):
                    # Re-score with the constructor's global max-min Z2. The Z2 term is
                    # candidate-independent within this combo, so the C scan still chose
                    # the same within-combo winner as the unfused path.
                    new_loads = state.loads.copy()
                    new_loads[j] += workload
                    score = (w1 * max(0, assign["exit"] - due)
                             + w2 * _z2(new_loads, bay_weights)
                             + w3 * (smax - prefs[j])
                             + 1e-4 * (assign["y"] + bb[3]))
                    pos_rank = rank[(assign["x"], assign["y"])]
                    combo_best.append((score, combo_order, pos_rank, assign))
                    combo_accepted += 1
                # Slot feasibility alone is insufficient: inserting this block may
                # obstruct an already scheduled future operation. The unfused path
                # tries the next position in this combo, so rescan without the rejected
                # position instead of discarding the whole combo.
            combo_order += 1
    combo_best.sort(key=lambda item: (item[0], item[1], item[2]))
    feasible: list[tuple[float, dict]] = []
    seen = set()
    for score, _combo, _pos, assign in combo_best:
        key = (assign["bay_id"], assign["x"], assign["y"], assign["orient_idx"],
               assign["entry"], assign["exit"])
        if key in seen:
            continue
        seen.add(key)
        feasible.append((score, assign))
        if len(feasible) >= cap:
            break
    if feasible:
        return feasible
    return _fallback_options(state, prob, bays, bid, bay_weights, w1, w2, w3)[:cap]


def _placement_options_python(state: State, prob: dict, bays: list[Bay], bid: int,
                              bay_weights: list[float], w1: float, w2: float,
                              w3: float, cap: int) -> list[tuple[float, dict]]:
    """Original per-position Python dispatcher, retained as the parity reference."""
    bd = prob["blocks"][bid]
    raw: list[tuple[float, dict]] = []
    for j, bay in enumerate(bays):
        active = [
            block for block, (_entry, exit_t)
            in zip(state.placed[j], state.schedules[j])
            if exit_t > bd["release_time"]
        ]
        aabbs = [b.bounding_rect() for b in active]
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            if (math.ceil(-bb[0]) > math.floor(bay.width - bb[2])
                    or math.ceil(-bb[1]) > math.floor(bay.height - bb[3])):
                continue
            positions = M._gen_candidates(bay, active, aabbs, bb)
            positions = list(dict.fromkeys(positions + _static_positions(bay, bb)))
            raw.extend(_slot_at_candidates(
                state, prob, bays, bid, j, oi, positions,
                bay_weights, w1, w2, w3))

    raw.sort(key=lambda item: item[0])
    feasible: list[tuple[float, dict]] = []
    seen = set()
    for score, a in raw:
        key = (a["bay_id"], a["x"], a["y"], a["orient_idx"],
               a["entry"], a["exit"])
        if key in seen:
            continue
        seen.add(key)
        if M._incr_feasible_insert(prob, bays, state.assignments, bid, a):
            feasible.append((score, a))
            if len(feasible) >= cap:
                break
    if feasible:
        return feasible
    return _fallback_options(state, prob, bays, bid, bay_weights, w1, w2, w3)[:cap]


def _placement_options_native_topk(
        state: State, prob: dict, bays: list[Bay], bid: int,
        bay_weights: list[float], w1: float, w2: float, w3: float,
        cap: int) -> list[tuple[float, dict]]:
    """Exact Python top-k semantics with one ranked native scan per bay/orientation."""
    bd = prob["blocks"][bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    workload, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    ranked: list[tuple[float, int, int, dict]] = []
    combo_order = 0
    for j, bay in enumerate(bays):
        active = [
            block for block, (_entry, exit_t)
            in zip(state.placed[j], state.schedules[j])
            if exit_t > rel
        ]
        aabbs = [block.bounding_rect() for block in active]
        try:
            packed = [block._cslot for block in state.placed[j]]
        except AttributeError:
            packed = [M._cslot_pack(block) for block in state.placed[j]]
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            if (math.ceil(-bb[0]) > math.floor(bay.width - bb[2])
                    or math.ceil(-bb[1]) > math.floor(bay.height - bb[3])):
                continue
            positions = M._gen_candidates(bay, active, aabbs, bb)
            positions = list(dict.fromkeys(positions + _static_positions(bay, bb)))
            base = M._base_pack(bid, bd, oi)
            if base is None:
                return _placement_options_python(
                    state, prob, bays, bid, bay_weights, w1, w2, w3, cap)
            pair_z2 = max(
                (abs(bay_weights[j] * (state.loads[j] + workload)
                     - bay_weights[jj] * state.loads[jj])
                 for jj in range(len(state.loads)) if jj != j),
                default=0.0)
            try:
                rows = _scan_ranked(
                    packed, state.schedules[j], base, positions,
                    bay.width, bay.height, bb[0], bb[1], bb[2], bb[3],
                    rel, proc, due, w1, w2, pair_z2, w3, smax - prefs[j], 1e-4)
            except Exception:  # noqa: BLE001 -- preserve the Python reference on failure
                return _placement_options_python(
                    state, prob, bays, bid, bay_weights, w1, w2, w3, cap)
            new_loads = state.loads.copy()
            new_loads[j] += workload
            z2 = _z2(new_loads, bay_weights)
            accepted = 0
            for local_order, (_native_score, px, py, entry, exit_t) in enumerate(rows):
                assignment = {
                    "block_id": bid, "bay_id": j, "x": px, "y": py,
                    "orient_idx": oi, "entry": entry, "exit": exit_t,
                }
                if not M._incr_feasible_insert(
                        prob, bays, state.assignments, bid, assignment):
                    continue
                score = (w1 * max(0, exit_t - due) + w2 * z2
                         + w3 * (smax - prefs[j]) + 1e-4 * (py + bb[3]))
                ranked.append((score, combo_order, local_order, assignment))
                accepted += 1
                if accepted >= cap:
                    break
            combo_order += 1

    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    feasible: list[tuple[float, dict]] = []
    seen = set()
    for score, _combo, _local, assignment in ranked:
        key = (assignment["bay_id"], assignment["x"], assignment["y"],
               assignment["orient_idx"], assignment["entry"], assignment["exit"])
        if key in seen:
            continue
        seen.add(key)
        feasible.append((score, assignment))
        if len(feasible) >= cap:
            break
    if feasible:
        return feasible
    return _fallback_options(state, prob, bays, bid, bay_weights, w1, w2, w3)[:cap]


def _placement_options(state: State, prob: dict, bays: list[Bay], bid: int,
                       bay_weights: list[float], w1: float, w2: float,
                       w3: float, cap: int) -> list[tuple[float, dict]]:
    # cap=1 is already semantics-preserving. FUSED_EXPAND is the older, intentionally
    # diverse one-per-combo experiment. FUSED_TOPK is the exact cap>1 replacement.
    if NATIVE_TOPK:
        return _placement_options_native_topk(
            state, prob, bays, bid, bay_weights, w1, w2, w3, cap)
    if FUSED and (cap == 1 or FUSED_EXPAND or FUSED_TOPK):
        return _placement_options_fused(
            state, prob, bays, bid, bay_weights, w1, w2, w3, cap,
            exact_topk=FUSED_TOPK)
    return _placement_options_python(
        state, prob, bays, bid, bay_weights, w1, w2, w3, cap)


def _insert(state: State, prob: dict, assignment: dict, w1: float,
            w3: float) -> State:
    child = state.clone()
    bid = assignment["block_id"]
    bd = prob["blocks"][bid]
    pref = max(bd["bay_preferences"]) - bd["bay_preferences"][assignment["bay_id"]]
    child.primary_cost += (w1 * max(0, assignment["exit"] - bd["due_date"])
                           + w3 * pref)
    M._insert_block(assignment, child.placed, child.schedules,
                    child.loads, prob["blocks"], child.assignments)
    child.order += (bid,)
    return child


def _urgency_key(prob: dict, bays: list[Bay], bid: int, mode: str):
    if mode == "edd":
        bd = prob["blocks"][bid]
        return (bd["due_date"], bd["processing_time"], bid)
    if mode == "slack":
        bd = prob["blocks"][bid]
        return (bd["due_date"] - bd["release_time"] - bd["processing_time"],
                bd["due_date"], bid)
    return _difficulty(prob, bays, bid)


def _urgent_frontier(prob: dict, bays: list[Bay], remaining: frozenset[int],
                     pool_size: int, mode: str | None = None) -> list[int]:
    mode = mode or ORDER_MODE
    return sorted(remaining, key=lambda b: _urgency_key(prob, bays, b, mode))[:pool_size]


def _probe_cost(state: State, prob: dict, bays: list[Bay], bids: list[int],
                bay_weights: list[float], w1: float, w2: float,
                w3: float, deadline: float) -> float:
    """Committed greedy rollout of the next urgent blocks on a scratch copy of the state.

    Independent per-block probes (ROLLOUT=0) price every upcoming block against the SAME
    uncongested snapshot, so two blocks that want the same space/window both look cheap.
    Committing each probe into a rollout state (ROLLOUT=1) makes later probes see the
    congestion earlier ones created, at essentially unchanged cost.  Measured A/B, rung-1
    raw: prob26 14,711,145 -> 13,432,364 with the rollout (-8.7%), prob27 unchanged; at
    L10 the rollout is WORSE on both (deep committed rollouts compound the greedy tail's
    own noise until it swamps the state-quality signal), so probe style is a per-rung
    portfolio parameter rather than one fixed choice."""
    if not bids:
        return 0.0
    if not ROLLOUT:
        total = 0.0
        for bid in bids[:LOOKAHEAD]:
            if time.monotonic() >= deadline:
                break
            options = _placement_options(
                state, prob, bays, bid, bay_weights, w1, w2, w3, cap=1)
            if not options:
                total += w1 * max(1, prob["blocks"][bid]["processing_time"])
            else:
                total += max(0.0, options[0][0] - w2 * _z2(state.loads, bay_weights))
        return total
    trial = state.clone()
    base = _partial_objective(trial, bay_weights, w2)
    penalty = 0.0
    for bid in bids[:LOOKAHEAD]:
        if time.monotonic() >= deadline:
            break
        options = _placement_options(
            trial, prob, bays, bid, bay_weights, w1, w2, w3, cap=1)
        if not options:
            penalty += w1 * max(1, prob["blocks"][bid]["processing_time"])
            continue
        assignment = options[0][1]
        bd = prob["blocks"][bid]
        pref = max(bd["bay_preferences"]) - bd["bay_preferences"][assignment["bay_id"]]
        trial.primary_cost += (w1 * max(0, assignment["exit"] - bd["due_date"])
                               + w3 * pref)
        M._insert_block(assignment, trial.placed, trial.schedules,
                        trial.loads, prob["blocks"], trial.assignments)
    return max(0.0, _partial_objective(trial, bay_weights, w2) - base) + penalty


def _rank(state: State, prob: dict, bays: list[Bay], bay_weights: list[float],
          w1: float, w2: float, w3: float, deadline: float) -> float:
    base = _partial_objective(state, bay_weights, w2)
    if LOOKAHEAD == 0 or not state.remaining:
        return base
    upcoming = _urgent_frontier(prob, bays, state.remaining, LOOKAHEAD)
    return base + 0.70 * _probe_cost(
        state, prob, bays, upcoming, bay_weights, w1, w2, w3, deadline)


def _signature(state: State, depth: int = 3) -> tuple:
    recent = state.order[-depth:]
    return tuple(
        (b, state.assignments[b]["bay_id"], state.assignments[b]["x"],
         state.assignments[b]["y"], state.assignments[b]["orient_idx"])
        for b in recent)


def _prune(states: list[State], width: int, prob: dict, bays: list[Bay],
          bay_weights: list[float], w1: float, w2: float, w3: float,
          deadline: float, keep: State | None = None) -> list[State]:
    scored = [(_rank(s, prob, bays, bay_weights, w1, w2, w3, deadline), i, s)
             for i, s in enumerate(states)]
    scored.sort(key=lambda item: (item[0], item[1]))
    kept = []
    seen = set()
    for _score, _i, state in scored:
        sig = _signature(state)
        if sig in seen:
            continue
        seen.add(sig)
        kept.append(state)
        if len(kept) >= width:
            break
    if keep is not None and not any(s.order == keep.order for s in kept):
        kept = kept[:-1] + [keep] if kept else [keep]
    return kept


def _advance_forced_edd(state: State, prob: dict, bays: list[Bay],
                        bay_weights: list[float], w1: float, w2: float,
                        w3: float) -> State:
    """One step of the dedicated strict-EDD lineage: always place the single most urgent
    (by true EDD, regardless of ORDER_MODE) remaining block. Kept in the beam unconditionally
    so dynamic ordering can never erase the validated EDD baseline entirely."""
    if not state.remaining:
        return state
    bid = _urgent_frontier(prob, bays, state.remaining, 1, mode="edd")[0]
    options = _placement_options(state, prob, bays, bid, bay_weights, w1, w2, w3, cap=1)
    if not options:
        options = _fallback_options(state, prob, bays, bid, bay_weights, w1, w2, w3)
    child = _insert(state, prob, options[0][1], w1, w3)
    child.remaining = state.remaining - {bid}
    return child


def _expand_state(parent: State, prob: dict, bays: list[Bay], bay_weights: list[float],
                  w1: float, w2: float, w3: float, frontier_size: int, choose_n: int,
                  place_branch: int) -> list[State]:
    """Branch a state over its 2-3 most urgent remaining blocks (the dynamic frontier),
    each combined with its top placement options -- not a fixed pre-ordered batch."""
    if not parent.remaining:
        return [parent]
    frontier = _urgent_frontier(prob, bays, parent.remaining, frontier_size)
    out = []
    for bid in frontier[:choose_n]:
        options = _placement_options(parent, prob, bays, bid, bay_weights,
                                     w1, w2, w3, cap=place_branch)
        for _score, assignment in options:
            child = _insert(parent, prob, assignment, w1, w3)
            child.remaining = parent.remaining - {bid}
            out.append(child)
    return out


def _expand_macro(parent: State, prob: dict, bays: list[Bay], bay_weights: list[float],
                  w1: float, w2: float, w3: float, macro_len: int, frontier_size: int,
                  choose_n: int, place_branch: int, active_width: int) -> list[State]:
    """Advance one lineage by up to `macro_len` blocks, choosing which block to place at
    EACH inner step from that state's own live frontier (not a fixed pre-ordered batch),
    with only a cheap partial-objective trim between inner steps -- the expensive
    lookahead-based rank/prune happens once per macro-step in the caller, not once per
    block, so branching a dynamic frontier costs the same order of work per block as the
    old fixed-batch design did."""
    local_states = [parent]
    for _ in range(macro_len):
        if not any(s.remaining for s in local_states):
            break
        expanded = []
        for state in local_states:
            expanded.extend(_expand_state(state, prob, bays, bay_weights, w1, w2, w3,
                                          frontier_size, choose_n, place_branch))
        if not expanded:
            return []
        expanded.sort(key=lambda s: _partial_objective(s, bay_weights, w2))
        local_states = expanded[:max(active_width, place_branch)]
    return local_states


def construct(prob: dict, budget: float) -> tuple[dict, dict]:
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    n_bays = len(bays)
    n = len(prob["blocks"])
    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    bay_weights = M._bay_weights(prob["bays"])
    start = time.monotonic()
    deadline = start + budget
    all_ids = frozenset(range(n))
    state0 = State({}, [[] for _ in bays], [[] for _ in bays],
                  [0.0] * n_bays, 0.0, (), all_ids)
    beam = [state0]
    forced_edd = state0.clone()

    offset = 0
    macro_i = 0
    while offset < n:
        macro_i += 1
        emergency = time.monotonic() >= deadline - max(2.0, 0.02 * budget)
        frontier_size = 1 if emergency else FRONTIER
        choose_n = 1 if emergency else min(CHOOSE, frontier_size)
        place_branch = 1 if emergency else PLACE_BRANCH
        active_width = 1 if emergency else BEAM
        macro_len = 1 if emergency else min(MACRO, n - offset)

        children = []
        for parent in beam[:active_width]:
            children.extend(_expand_macro(parent, prob, bays, bay_weights, w1, w2, w3,
                                          macro_len, frontier_size, choose_n, place_branch,
                                          active_width))
        for _ in range(macro_len):
            forced_edd = _advance_forced_edd(forced_edd, prob, bays, bay_weights, w1, w2, w3)

        if not children:
            raise RuntimeError(f"beam died while placing macro-step at offset {offset}")
        beam = _prune(children, active_width, prob, bays, bay_weights, w1, w2, w3,
                     deadline, keep=forced_edd)
        offset += macro_len
        if LOG:
            best = min(_partial_objective(s, bay_weights, w2) for s in beam)
            print(f"macro {offset:>3}/{n}  beam={len(beam):>2} "
                  f"partial={best:,.0f} elapsed={time.monotonic() - start:.1f}s",
                  flush=True)

    best_sol = None
    best_rc = None
    for state in sorted(beam, key=lambda s: _partial_objective(s, bay_weights, w2)):
        sol = {"operations": M._build_operations(state.assignments)}
        rc = M.check_feasibility(prob, sol)
        if rc["feasible"] and (best_rc is None or rc["objective"] < best_rc["objective"]):
            best_sol, best_rc = sol, rc
    if best_sol is None:
        raise RuntimeError("no completed beam state passed the authoritative checker")
    return best_sol, best_rc


def _polish(prob: dict, sol: dict, deadline: float) -> tuple[dict, dict]:
    """Settle the independently constructed basin without loading any reference."""
    rc = M.check_feasibility(prob, sol)
    if not rc["feasible"] or time.monotonic() >= deadline - 0.5:
        return sol, rc
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    blocks = prob["blocks"]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    assignments, placed, schedules, loads = M._parse_solution(prob, sol)
    settled, _ = M._reinsertion_engine(
        prob, bays, blocks, bay_weights, w1, w2, w3,
        assignments, placed, schedules, loads, rc["objective"], deadline)
    settled_rc = M.check_feasibility(prob, settled)
    if settled_rc["feasible"] and settled_rc["objective"] < rc["objective"]:
        return settled, settled_rc
    return sol, rc


# Progressive-widening schedule.  Construction is deterministic per rung, so every rung
# explores a genuinely different tree -- rerunning an identical rung would be wasted
# budget.  Probe style (ROLLOUT) is a rung parameter: the committed rollout at shallow
# lookahead is the measured-best prob26-class pass, the independent probe at L10 is the
# measured-best prob27-class pass, and keep-best gates both.  CHOOSE stays at 2: the
# CHOOSE=3 rungs of the first schedule over-branched, collapsed to the forced-EDD
# fallback on both probe instances, and wasted their whole slice.
_SCHEDULE = (
    dict(BEAM=6, FRONTIER=8, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=6,
         ROLLOUT=True, FUSED_EXPAND=False, ORDER_MODE="edd", RUN_CAP=60.0),
    dict(BEAM=8, FRONTIER=10, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=10,
         ROLLOUT=False, FUSED_EXPAND=True, ORDER_MODE="difficulty", RUN_CAP=130.0),
    dict(BEAM=6, FRONTIER=8, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=6,
         ROLLOUT=True, FUSED_EXPAND=True, ORDER_MODE="difficulty", RUN_CAP=60.0),
    dict(BEAM=8, FRONTIER=10, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=10,
         ROLLOUT=False, FUSED_EXPAND=False, ORDER_MODE="edd", RUN_CAP=110.0),
    dict(BEAM=8, FRONTIER=10, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=8,
         ROLLOUT=True, FUSED_EXPAND=False, ORDER_MODE="edd", RUN_CAP=100.0),
    dict(BEAM=6, FRONTIER=8, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=10,
         ROLLOUT=True, FUSED_EXPAND=True, ORDER_MODE="difficulty", RUN_CAP=80.0),
    dict(BEAM=10, FRONTIER=12, CHOOSE=2, MACRO=3, PLACE_BRANCH=2, LOOKAHEAD=8,
         ROLLOUT=True, FUSED_EXPAND=False, ORDER_MODE="edd", RUN_CAP=120.0),
)
_MIN_PASS_S = 20.0


def _next_rung(idx: int, prev: dict | None) -> dict:
    """Schedule rung `idx`, or -- past the schedule's end -- keep widening the previous
    rung so the portfolio never runs out of new work while budget remains."""
    if idx < len(_SCHEDULE):
        return dict(_SCHEDULE[idx])
    widened = dict(prev)
    widened["BEAM"] += 2
    widened["LOOKAHEAD"] += 2
    widened["FRONTIER"] = max(widened["FRONTIER"], widened["BEAM"])
    return widened


def _apply_rung(params: dict) -> None:
    globals().update({key: value for key, value in params.items() if key != "RUN_CAP"})


def _reset_order_state() -> None:
    """Make each portfolio constructor independent of earlier polish passes."""
    M._order_keys.clear()
    M._order_accepts = 0


def _solution_order_keys(sol: dict) -> dict[str, list[tuple[str, int]]]:
    """Recover same-time operation ordering so settlement preserves the winning rung."""
    return {
        str(time_key): [(op["type"], op["block_id"]) for op in operations]
        for time_key, operations in sol["operations"].items()
    }


def _settle_full(prob: dict, sol: dict, deadline: float) -> tuple[dict, dict]:
    """Full settlement of the portfolio's best: v95's own proven monotone passes
    (space-time-ranked depth2/K12 ejection chains to stall, cross-bay relocate, deep-room)
    looped until stall or deadline.  The per-pass polish is only the reinsertion engine,
    which converges in seconds; v95's reference objectives come from its COMPLETE stack,
    so judging this constructor without these passes systematically understates it
    (measured ejection-chain gains on prob27-class incumbents alone were 0.9M-1.5M in
    prior sessions).  Keep-best gated by the authoritative checker."""
    rc = M.check_feasibility(prob, sol)
    if not rc["feasible"] or time.monotonic() >= deadline - 2.0:
        return sol, rc
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    blocks = prob["blocks"]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    assignments, placed, schedules, loads = M._parse_solution(prob, sol)
    best = rc["objective"]
    old = (M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME)
    M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME = 2, 12, True
    try:
        improved = True
        while improved and time.monotonic() < deadline - 1.0:
            improved = False
            while time.monotonic() < deadline - 1.0:
                before = best
                best = M._ejection_chain_pass(
                    prob, bays, blocks, bay_weights, w1, w2, w3,
                    assignments, placed, schedules, loads, best, deadline - 1.0)
                if best >= before - 1e-6:
                    break
                improved = True
            if time.monotonic() < deadline - 1.0 and M._xbay_relocate_pass(
                    prob, bays, blocks, bay_weights, w1, w2, w3,
                    assignments, placed, schedules, loads, deadline - 0.5):
                improved = True
            if time.monotonic() < deadline - 1.0 and M._deep_room_pass(
                    prob, bays, blocks, bay_weights, w1, w2, w3,
                    assignments, placed, schedules, loads, deadline - 0.5):
                improved = True
            best = M._compute_objective_approx(prob, assignments, loads, bay_weights)
    finally:
        M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME = old
    cand = {"operations": M._build_operations(assignments)}
    crc = M.check_feasibility(prob, cand)
    if crc["feasible"] and crc["objective"] < rc["objective"]:
        return cand, crc
    return sol, rc


def construct_rung0(prob: dict, budget: float) -> tuple[dict, dict]:
    """The single validated rung-0 construction (the measured-best prob26-class pass) plus
    its light reinsertion polish -- NO settlement.  This is the cheap access probe the v99
    race uses to read the basin: on prob_26 it reaches 13,296,017 by ~47s, already below
    the core arm's full-budget 15,363,672, so a ~55s probe cleanly reveals when the access
    basin is the better one.  construct() returns as soon as every block is placed, so it
    self-limits to the instance size rather than burning the whole window."""
    _reset_order_state()
    _apply_rung(_SCHEDULE[0])
    sol, rc = construct(prob, budget)
    if POLISH:
        sol, rc = _polish(prob, sol,
                          min(time.monotonic() + budget, time.monotonic() + POLISH_CAP))
    return sol, rc


def settle(prob: dict, sol: dict, deadline: float) -> tuple[dict, dict]:
    """Full settlement of a constructed access solution via v95's proven monotone passes,
    preserving its same-time operation ordering.  Splitting settle out of construction is
    the profiling win: settling rung-0 immediately reaches prob_26's 12,949,578 by ~80s,
    the identical value the blind full-budget portfolio takes 266s to find (its 186s of
    progressive-widening middle rungs are wasted on this class)."""
    _reset_order_state()
    M._order_keys.update(_solution_order_keys(sol))
    return _settle_full(prob, sol, deadline)


def rung0_settle(prob: dict, budget: float) -> tuple[dict, dict]:
    """Convenience composition: rung-0 construct then immediate full settle within `budget`.
    keep-best/checker gated throughout, so a short or emergency-degraded rung can never
    return worse than the trivial fallback the caller already banked."""
    started = time.monotonic()
    deadline = started + budget
    settle_reserve = min(budget * 0.4, 38.0)
    construct_budget = max(1.0, deadline - settle_reserve - time.monotonic() - 2.0)
    sol, _rc = construct_rung0(prob, construct_budget)
    return settle(prob, sol, deadline - 1.0)


def portfolio(prob: dict, budget: float) -> tuple[dict, dict]:
    """Keep-best progressive-widening portfolio over the WHOLE budget: construct+polish at
    each rung, keep the best checker-feasible polished result.  A rung that overruns is
    caught by construct()'s own emergency degradation (it always completes), and a degraded
    tail can never regress the portfolio -- keep-best gates every pass."""
    started = time.monotonic()
    deadline = started + budget
    construct_deadline = deadline - SETTLE_RESERVE
    best_sol, best_rc, best_tag = None, None, ""
    best_order_keys = None
    params: dict | None = None
    idx = 0
    while construct_deadline - time.monotonic() >= _MIN_PASS_S:
        params = _next_rung(idx, params)
        _apply_rung(params)
        tag = (f"B{params['BEAM']}/F{params['FRONTIER']}/C{params['CHOOSE']}"
               f"/P{params['PLACE_BRANCH']}/L{params['LOOKAHEAD']}"
               f"/R{1 if params.get('ROLLOUT', True) else 0}"
               f"/E{1 if params.get('FUSED_EXPAND', False) else 0}"
               f"/O{params.get('ORDER_MODE', 'edd')[0]}")
        pass_start = time.monotonic()
        pass_deadline = min(construct_deadline,
                            pass_start + float(params.get("RUN_CAP", 120.0)))
        _reset_order_state()
        try:
            sol, rc = construct(prob, pass_deadline - time.monotonic() - 5.0)
        except RuntimeError as exc:
            print(f"pass {idx + 1} [{tag}] construction failed ({exc})", flush=True)
            idx += 1
            continue
        raw = rc["objective"]
        if POLISH:
            polish_deadline = min(pass_deadline, time.monotonic() + POLISH_CAP)
            sol, rc = _polish(prob, sol, polish_deadline)
        if best_rc is None or rc["objective"] < best_rc["objective"]:
            best_sol, best_rc, best_tag = sol, rc, tag
            best_order_keys = _solution_order_keys(sol)
        print(f"pass {idx + 1} [{tag}] raw={raw:,.0f} polished={rc['objective']:,.0f} "
              f"pass_time={time.monotonic() - pass_start:.1f}s "
              f"best={best_rc['objective']:,.0f} [{best_tag}] "
              f"elapsed={time.monotonic() - started:.1f}s", flush=True)
        idx += 1
    if best_sol is None:
        raise RuntimeError("portfolio produced no feasible construction")
    _reset_order_state()
    M._order_keys.update(best_order_keys)
    pre_settle = best_rc["objective"]
    best_sol, best_rc = _settle_full(prob, best_sol, deadline - 1.0)
    print(f"SETTLE {pre_settle:,.0f} -> {best_rc['objective']:,.0f} "
          f"elapsed={time.monotonic() - started:.1f}s", flush=True)
    return best_sol, best_rc


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    instance_path, budget_s, output_path = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    with open(instance_path, encoding="utf-8") as fh:
        prob = json.load(fh)
    if LIMIT and LIMIT < len(prob["blocks"]):
        prob = dict(prob)
        prob["blocks"] = prob["blocks"][:LIMIT]
        prob["name"] = f"{prob.get('name', 'instance')}_first{LIMIT}"
        print(f"SMOKE MODE: first {LIMIT} blocks only", flush=True)
    M._blk_memo.clear()
    M._base_packs.clear()
    _reset_order_state()
    started = time.monotonic()
    if PORTFOLIO:
        sol, rc = portfolio(prob, budget_s)
    else:
        sol, rc = construct(prob, budget_s)
        raw_obj = rc["objective"]
        if POLISH:
            sol, rc = _polish(prob, sol, started + budget_s)
            print(f"POLISH {raw_obj:,.0f} -> {rc['objective']:,.0f}", flush=True)
    elapsed = time.monotonic() - started
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(sol, fh, indent=2, sort_keys=True)
    print(f"FINAL feasible={rc['feasible']} objective={rc['objective']:,.0f} "
          f"Z1={rc['obj1']:,.0f} Z2={rc['obj2']:,.0f} Z3={rc['obj3']:,.0f} "
          f"elapsed={elapsed:.1f}s output={output_path}", flush=True)


if __name__ == "__main__":
    main()
