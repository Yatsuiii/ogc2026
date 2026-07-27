"""From-empty chronological event-dispatch beam search for OGC 2026.

This constructor never consumes an incumbent.  Unlike insertion-order constructors,
it advances a real event clock and decides which released block enters now.  Waiting
until the next release/exit is an explicit branch, so the search can preserve a crane
corridor instead of assigning every block its earliest slot in an abstract schedule.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SUB = os.path.join(ROOT, "archive/workspaces/submission_v102_router_work")
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
from utils import Bay, Block, check_collisions, check_entry, check_exit, check_feasibility  # noqa: E402
import _v95_core as core  # noqa: E402


BEAM = max(1, int(os.environ.get("ED_BEAM", "32")))
READY = max(1, int(os.environ.get("ED_READY", "5")))
PLACE = max(1, int(os.environ.get("ED_PLACE", "2")))
POS_CAP = max(1, int(os.environ.get("ED_POS", "18")))
GRID = os.environ.get("ED_GRID", "1") == "1"
LOG = os.environ.get("ED_LOG", "1") == "1"
FAST = os.environ.get("ED_FAST", "1") == "1"
SHADOW = os.environ.get("ED_SHADOW", "0") == "1"
_shadow_calls = 0
_shadow_mismatches = 0


@dataclass(slots=True)
class Assignment:
    block_id: int
    bay_id: int
    x: int
    y: int
    orient_idx: int
    entry: int
    exit: int


@dataclass(slots=True)
class State:
    now: int
    assignments: dict[int, Assignment]
    active: list[list[int]]
    remaining: frozenset[int]
    loads: tuple[float, ...]
    primary: float
    wait_count: int = 0

    def clone(self) -> "State":
        return State(
            self.now,
            dict(self.assignments),
            [x.copy() for x in self.active],
            self.remaining,
            self.loads,
            self.primary,
            self.wait_count,
        )


def _bay_weights(prob: dict) -> list[float]:
    areas = [b["width"] * b["height"] for b in prob["bays"]]
    avg = sum(areas) / len(areas)
    return [avg / area for area in areas]


def _z2(loads: tuple[float, ...], weights: list[float]) -> float:
    values = [a * b for a, b in zip(loads, weights)]
    return max(values) - min(values)


def _active_objects(state: State, prob: dict, bay_id: int) -> tuple[list[Block], list[tuple[int, int]]]:
    blocks: list[Block] = []
    sched: list[tuple[int, int]] = []
    for bid in state.active[bay_id]:
        a = state.assignments[bid]
        if a.exit <= state.now:
            continue
        blocks.append(Block(bid, prob["blocks"][bid], a.x, a.y, a.orient_idx))
        sched.append((a.entry, a.exit))
    return blocks, sched


def _advance(state: State, new_time: int) -> State:
    out = state.clone()
    out.now = new_time
    out.active = [
        [bid for bid in ids if out.assignments[bid].exit > new_time]
        for ids in out.active
    ]
    out.wait_count += 1
    return out


def _grid_positions(bay: Bay, bb: tuple[float, float, float, float]) -> list[tuple[int, int]]:
    if not GRID:
        return []
    x0, y0, x1, y1 = bb
    xmin, ymin = math.ceil(-x0), math.ceil(-y0)
    xmax, ymax = math.floor(bay.width - x1), math.floor(bay.height - y1)
    if xmin > xmax or ymin > ymax:
        return []
    xs = sorted({xmin, xmax, (xmin + xmax) // 2, xmin + (xmax - xmin) // 3,
                 xmin + 2 * (xmax - xmin) // 3})
    ys = sorted({ymin, ymax, (ymin + ymax) // 2, ymin + (ymax - ymin) // 3,
                 ymin + 2 * (ymax - ymin) // 3})
    return [(x, y) for x in xs for y in ys]


def _candidate_positions(bay: Bay, active: list[Block], bb: tuple) -> list[tuple[int, int]]:
    points = bg._candidate_positions(bay.width, bay.height, active, bb)
    points.extend(_grid_positions(bay, bb))
    return list(dict.fromkeys(points))[:POS_CAP]


def _pair_conflict(new_blk: Block, entry: int, exit_t: int, bay: Bay,
                   other: Block, other_entry: int, other_exit: int) -> bool:
    """Exact checks needed when a new block is inserted chronologically."""
    if not (entry < other_exit and other_entry < exit_t):
        return False
    # Existing block is present when the new one descends.
    if other_entry < entry < other_exit and check_entry(bay, [other], new_blk, fast=True):
        return True
    # Simultaneous entry follows Stage-5 block-id order.
    if other_entry == entry:
        lo, hi = (other, new_blk) if other.block_id < new_blk.block_id else (new_blk, other)
        if check_entry(bay, [lo], hi, fast=True):
            return True
    # Whichever block exits first must be removable while the other remains.
    if entry < other_exit < exit_t and check_exit(bay, [other, new_blk], other, fast=True):
        return True
    if other_entry < exit_t < other_exit and check_exit(bay, [new_blk, other], new_blk, fast=True):
        return True
    if other_exit == exit_t:
        lo, hi = (other, new_blk) if other.block_id < new_blk.block_id else (new_blk, other)
        if check_exit(bay, [lo, hi], lo, fast=True):
            return True
    # Equal/coincident windows still require non-overlapping final footprints.
    return bool(check_collisions(bay, [new_blk, other]))


def _feasible_now(state: State, prob: dict, bays: list[Bay], bid: int,
                  bay_id: int, x: int, y: int, oi: int) -> bool:
    global _shadow_calls, _shadow_mismatches
    bd = prob["blocks"][bid]
    entry = state.now
    exit_t = entry + int(bd["processing_time"])
    candidate = {"block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                 "orient_idx": oi, "entry": entry, "exit": exit_t}
    if FAST:
        current = {
            key: {"block_id": value.block_id, "bay_id": value.bay_id,
                  "x": value.x, "y": value.y, "orient_idx": value.orient_idx,
                  "entry": value.entry, "exit": value.exit}
            for key, value in state.assignments.items()
        }
        fast_ok = core._incr_feasible_insert(prob, bays, current, bid, candidate)
        if not SHADOW:
            return fast_ok

    new_blk = Block(bid, bd, x, y, oi)
    bay = bays[bay_id]
    if not bay.contains_block(new_blk):
        py_ok = False
    else:
        py_ok = True
        active, sched = _active_objects(state, prob, bay_id)
        for other, (other_entry, other_exit) in zip(active, sched):
            if _pair_conflict(new_blk, entry, exit_t, bay, other, other_entry, other_exit):
                py_ok = False
                break
    if FAST and SHADOW:
        _shadow_calls += 1
        if fast_ok != py_ok:
            _shadow_mismatches += 1
        return fast_ok
    return py_ok


def _placement_options(state: State, prob: dict, bays: list[Bay], bid: int,
                       weights: list[float]) -> list[tuple[float, Assignment]]:
    bd = prob["blocks"][bid]
    w = prob["weights"]
    due = int(bd["due_date"])
    proc = int(bd["processing_time"])
    prefs = bd["bay_preferences"]
    pref_max = max(prefs)
    options: list[tuple[float, Assignment]] = []
    for bay_id, bay in enumerate(bays):
        active, _sched = _active_objects(state, prob, bay_id)
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            for x, y in _candidate_positions(bay, active, bb):
                if not _feasible_now(state, prob, bays, bid, bay_id, x, y, oi):
                    continue
                loads = list(state.loads)
                loads[bay_id] += float(bd["workload"])
                exit_t = state.now + proc
                score = (
                    w["w1"] * max(0, exit_t - due)
                    + w["w2"] * _z2(tuple(loads), weights)
                    + w["w3"] * (pref_max - prefs[bay_id])
                    + 0.02 * (y + bb[3])
                )
                options.append((score, Assignment(
                    bid, bay_id, int(x), int(y), oi, state.now, exit_t)))
    options.sort(key=lambda item: item[0])
    # Keep distinct bay/orientation choices before near-identical positions.
    out: list[tuple[float, Assignment]] = []
    seen: set[tuple[int, int]] = set()
    for item in options:
        sig = (item[1].bay_id, item[1].orient_idx)
        if sig in seen and len(out) < PLACE:
            continue
        out.append(item)
        seen.add(sig)
        if len(out) >= PLACE:
            break
    return out


def _urgency(prob: dict, state: State, bid: int) -> tuple:
    bd = prob["blocks"][bid]
    proc = int(bd["processing_time"])
    due = int(bd["due_date"])
    slack_now = due - state.now - proc
    pref_span = max(bd["bay_preferences"]) - min(bd["bay_preferences"])
    return (slack_now, due, -pref_span, -proc, bid)


def _next_event(state: State, prob: dict) -> int | None:
    times = [state.assignments[bid].exit for ids in state.active for bid in ids
             if state.assignments[bid].exit > state.now]
    times.extend(int(prob["blocks"][bid]["release_time"]) for bid in state.remaining
                 if int(prob["blocks"][bid]["release_time"]) > state.now)
    return min(times) if times else None


def _optimistic_key(state: State, prob: dict, weights: list[float]) -> tuple:
    w = prob["weights"]
    lower = state.primary
    for bid in state.remaining:
        bd = prob["blocks"][bid]
        earliest = max(state.now, int(bd["release_time"])) + int(bd["processing_time"])
        lower += w["w1"] * max(0, earliest - int(bd["due_date"]))
    lower += w["w2"] * _z2(state.loads, weights)
    return (lower, len(state.remaining), state.now, state.wait_count)


def _apply(state: State, prob: dict, assignment: Assignment) -> State:
    out = state.clone()
    bid = assignment.block_id
    out.assignments[bid] = assignment
    out.active[assignment.bay_id].append(bid)
    out.remaining = frozenset(x for x in state.remaining if x != bid)
    loads = list(state.loads)
    loads[assignment.bay_id] += float(prob["blocks"][bid]["workload"])
    out.loads = tuple(loads)
    bd = prob["blocks"][bid]
    prefs = bd["bay_preferences"]
    w = prob["weights"]
    out.primary += (
        w["w1"] * max(0, assignment.exit - int(bd["due_date"]))
        + w["w3"] * (max(prefs) - prefs[assignment.bay_id])
    )
    return out


def _signature(state: State) -> tuple:
    active_counts = tuple(len(x) for x in state.active)
    load_bucket = tuple(int(x // 25) for x in state.loads)
    return (len(state.remaining), state.now, active_counts, load_bucket)


def _prune(states: list[State], prob: dict, weights: list[float]) -> list[State]:
    states.sort(key=lambda s: _optimistic_key(s, prob, weights))
    out: list[State] = []
    per_sig: dict[tuple, int] = {}
    for state in states:
        sig = _signature(state)
        if per_sig.get(sig, 0) >= 3:
            continue
        per_sig[sig] = per_sig.get(sig, 0) + 1
        out.append(state)
        if len(out) >= BEAM:
            break
    return out


def _solution(state: State) -> dict:
    rows = [{
        "block_id": a.block_id,
        "bay_id": a.bay_id,
        "x": a.x,
        "y": a.y,
        "orient_idx": a.orient_idx,
        "entry_time": a.entry,
        "exit_time": a.exit,
    } for a in state.assignments.values()]
    return {"operations": bg._build_operations(rows)}


def construct(prob: dict, budget: float) -> tuple[dict | None, dict]:
    started = time.monotonic()
    deadline = started + budget
    bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
    weights = _bay_weights(prob)
    n = len(prob["blocks"])
    now = min(int(b["release_time"]) for b in prob["blocks"])
    beam = [State(now, {}, [[] for _ in bays], frozenset(range(n)),
                  tuple(0.0 for _ in bays), 0.0)]
    best: tuple[float, dict, dict] | None = None
    rounds = 0

    while beam and time.monotonic() < deadline - 0.25:
        children: list[State] = []
        for state in beam:
            if not state.remaining:
                sol = _solution(state)
                rc = check_feasibility(prob, sol)
                if rc.get("feasible") and (best is None or rc["objective"] < best[0]):
                    best = (float(rc["objective"]), sol, rc)
                continue

            ready = [bid for bid in state.remaining
                     if int(prob["blocks"][bid]["release_time"]) <= state.now]
            ready.sort(key=lambda bid: _urgency(prob, state, bid))
            placed_any = False
            for bid in ready[:READY]:
                for _score, assignment in _placement_options(
                        state, prob, bays, bid, weights):
                    children.append(_apply(state, prob, assignment))
                    placed_any = True

            event = _next_event(state, prob)
            # Waiting is always retained when congestion can change.  It is the key
            # behavior absent from earliest-slot insertion constructors.
            if event is not None and event > state.now:
                children.append(_advance(state, event))
            elif not placed_any:
                break

        if not children:
            break
        beam = _prune(children, prob, weights)
        rounds += 1
        if LOG and rounds % 25 == 0:
            lead = beam[0]
            print(f"[event] round={rounds} left={len(lead.remaining)} t={lead.now} "
                  f"beam={len(beam)} elapsed={time.monotonic()-started:.1f}s", flush=True)

    meta = {"rounds": rounds, "elapsed": time.monotonic() - started,
            "complete": best is not None, "shadow_calls": _shadow_calls,
            "shadow_mismatches": _shadow_mismatches}
    if best is None:
        return None, meta
    meta["objective"] = best[0]
    meta["rc"] = best[2]
    return best[1], meta


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit("event_dispatch.py INSTANCE BUDGET OUT_JSON META_JSON")
    with open(sys.argv[1], encoding="utf-8") as fh:
        prob = json.load(fh)
    sol, meta = construct(prob, float(sys.argv[2]))
    if sol is not None:
        with open(sys.argv[3], "w", encoding="utf-8") as fh:
            json.dump(sol, fh, indent=2)
    with open(sys.argv[4], "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print(json.dumps(meta, indent=2), flush=True)


if __name__ == "__main__":
    main()
