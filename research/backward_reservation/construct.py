"""
Bidirectional (backward-reservation) constructor for OGC 2026 -- research axis.

Core hypothesis
---------------
The shipped pipeline places almost every block at its EARLIEST feasible slot.
On dense, low-slack, tardiness-dominated instances (prob_32 class: w1 >> w2,w3),
easy blocks placed early can consume the space-time footprint and crane corridor
that a critical (tight-slack / bulky / tall) block needs, forcing that block
tardy. This constructor reserves space-time for a CRITICAL SUBSET first, placing
them at their LATEST on-time slot (a real latest-feasible search, not an
earliest-slot call with a flipped score), then fills the remaining blocks forward
with ordinary EDD / earliest-feasible construction.

Everything here builds a solution FROM EMPTY using the authoritative geometry and
crane checks in utils.py. It never reads v102 assignments, timings, positions,
or objective.

Nothing about this constructor is tuned to a specific instance; the knobs
(reservation fraction, criticality weights, placement tie-break, beam) are the
experiment surface.
"""
from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass, field

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(_ROOT, "dev", "_smoke_extract"))

from utils import (  # noqa: E402
    Bay,
    Block,
    check_collisions,
    check_entry,
    check_exit,
)
from baseline_greedy import (  # noqa: E402
    _block_bbox,
    _build_operations,
    _candidate_positions,
    _time_overlaps,
)


# ---------------------------------------------------------------------------
# Mutable per-bay placement state (shared by backward and forward passes)
# ---------------------------------------------------------------------------

@dataclass
class BayState:
    """Placed blocks in one bay plus their [entry, exit) schedules and load.

    `placed[k]` and `sched[k]` are parallel: index k refers to the same block.
    This mirrors the (bay_placed, bay_schedule) pairing used everywhere in the
    baseline and in check_feasibility, so the same authoritative checks apply.
    """
    bay: Bay
    placed: list[Block] = field(default_factory=list)
    sched: list[tuple[int, int]] = field(default_factory=list)
    load: float = 0.0

    def add(self, blk: Block, entry: int, exit_t: int, workload: float) -> None:
        self.placed.append(blk)
        self.sched.append((entry, exit_t))
        self.load += workload


# ---------------------------------------------------------------------------
# Latest-feasible-slot search (the genuinely new primitive)
# ---------------------------------------------------------------------------

def find_latest_slot(new_blk: Block,
                     bay: Bay,
                     placed_in_bay: list[Block],
                     schedule_in_bay: list[tuple[int, int]],
                     r_time: int,
                     proc: int,
                     hi_entry: int) -> tuple[int | None, int | None]:
    """Latest fully-feasibility-preserving (entry, exit_t) in [r_time, hi_entry].

    Probes every integer entry largest-first and returns the first that passes
    `_placement_feasible` (see that function for why a plain Stage-2/3/4 check is
    not enough for out-of-time-order insertion). Returns (None, None) if no entry
    in range works. Ranges are tiny on the target cell (slack <= ~10), and
    feasibility is piecewise-constant between schedule event points, so the
    integer sweep is exact, not an approximation.
    """
    if hi_entry < r_time:
        return None, None
    for entry in range(hi_entry, r_time - 1, -1):
        exit_t = entry + proc
        if _placement_feasible(new_blk, entry, exit_t, bay, placed_in_bay, schedule_in_bay):
            return entry, exit_t
    return None, None


def find_earliest_slot(new_blk: Block,
                       bay: Bay,
                       placed_in_bay: list[Block],
                       schedule_in_bay: list[tuple[int, int]],
                       r_time: int,
                       proc: int) -> tuple[int | None, int | None]:
    """Earliest fully-feasibility-preserving (entry, exit_t) with entry >= r_time.

    Same predicate as find_latest_slot, smallest-first. Candidate entries are the
    schedule event points (r_time and every placed block's exit), matching
    baseline_greedy._find_earliest_slot, but the acceptance test additionally
    forbids breaking any already-placed block's crane feasibility, which the
    baseline defers to a post-hoc repair loop.
    """
    candidate_entries = sorted({r_time} | {e for _, e in schedule_in_bay if e > r_time})
    for entry_candidate in candidate_entries:
        entry = max(r_time, entry_candidate)
        exit_t = entry + proc
        if _placement_feasible(new_blk, entry, exit_t, bay, placed_in_bay, schedule_in_bay):
            return entry, exit_t
    return None, None


def _placement_feasible(new_blk: Block, entry: int, exit_t: int, bay: Bay,
                        placed: list[Block], sched: list[tuple[int, int]]) -> bool:
    """True iff inserting new_blk at [entry, exit_t) keeps the WHOLE bay feasible.

    A plain mirror of check_feasibility Stages 2-4 for the new block is not
    sufficient when blocks are inserted out of time order (the reservation pass
    places late blocks first, then the forward pass inserts earlier-entering
    blocks). An earlier-entering block can be present during an already-placed
    block's crane entry/exit and retroactively obstruct it -- a violation the
    incremental new-vs-existing checks never see. So this predicate checks BOTH
    directions:

      own descent  : existing blocks present at new's entry must not block it.
      own ascent   : existing blocks present at new's exit must not block it.
      interior      : blocks fully inside [entry, exit_t) must not collide.
      induced descent: for each existing X whose entry falls in (entry, exit_t),
                       new (now present at X's entry) must not block X's descent.
      induced ascent : for each existing X whose exit falls in (entry, exit_t),
                       new must not block X's ascent.
    The remaining time-overlap cases (boundary overlaps, containment) are covered
    by the crane checks' j==k final-position branch, exactly as in
    check_feasibility. Equal-time events (Stage 5) are replayed in EXIT-before-
    ENTRY, then block_id order, so simultaneous entries/exits in the same bay are
    checked in that id order below.
    """
    # Own descent (Stage 2): present = {b : a_b < entry < e_b}.
    present_at_entry = [b for b, (a, e) in zip(placed, sched) if a < entry < e]
    if check_entry(bay, present_at_entry, new_blk, fast=True):
        return False
    # Own ascent (Stage 3): present = {b : a_b < exit_t < e_b} + new itself.
    present_at_exit = [new_blk] + [b for b, (a, e) in zip(placed, sched) if a < exit_t < e]
    if check_exit(bay, present_at_exit, new_blk, fast=True):
        return False
    # Per-existing-block Stage-4 / induced-crane / Stage-5 checks.
    for b_other, (a_o, e_o) in zip(placed, sched):
        if _induced_conflict(new_blk, entry, exit_t, bay, b_other, a_o, e_o):
            return False
    return True


def _induced_conflict(new_blk: Block, entry: int, exit_t: int, bay: Bay,
                      b_other: Block, a_o: int, e_o: int) -> bool:
    """True if inserting new_blk conflicts with already-placed b_other (same bay).

    Covers the checks that the plain own-entry/own-exit tests miss when blocks
    are inserted out of time order: interior collision, new obstructing b_other's
    crane path, and Stage-5 simultaneous entry/exit ordering (lower block_id acts
    first, so it is 'present' for the higher-id block).
    """
    # interior collision (Stage 4)
    if (entry <= a_o and e_o <= exit_t and _time_overlaps(entry, exit_t, a_o, e_o)
            and check_collisions(bay, [new_blk, b_other])):
        return True
    # new present at b_other's entry -> must not block its descent
    if entry < a_o < exit_t and check_entry(bay, [new_blk], b_other, fast=True):
        return True
    # new present at b_other's exit -> must not block its ascent
    if entry < e_o < exit_t and check_exit(bay, [b_other, new_blk], b_other, fast=True):
        return True
    # Stage-5 simultaneous entry: lower block_id descends with the higher present
    if a_o == entry:
        lo, hi = (b_other, new_blk) if b_other.block_id < new_blk.block_id else (new_blk, b_other)
        if check_entry(bay, [lo], hi, fast=True):
            return True
    # Stage-5 simultaneous exit: lower block_id ascends with the higher present
    if e_o == exit_t:
        lo, hi = (b_other, new_blk) if b_other.block_id < new_blk.block_id else (new_blk, b_other)
        if check_exit(bay, [lo, hi], lo, fast=True):
            return True
    return False


# ---------------------------------------------------------------------------
# Block criticality ranking
# ---------------------------------------------------------------------------

def _zscore(vals: list[float]) -> list[float]:
    n = len(vals)
    if n == 0:
        return []
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    sd = math.sqrt(var) if var > 1e-12 else 1.0
    return [(v - mean) / sd for v in vals]


@dataclass
class BlockInfo:
    bid: int
    release: int
    due: int
    proc: int
    workload: float
    slack: int
    foot_area: float        # min layer-0 footprint area over orientations
    n_layers: int           # max layer count over orientations (crane sweep demand)
    pref_conc: float        # preference concentration (max - mean of preferences)
    crit: float = 0.0       # composite criticality score (higher = reserve first)


def rank_blocks(prob_info: dict, weights: dict) -> list[BlockInfo]:
    """Per-block criticality. Higher `crit` -> reserve earlier.

    Features (each z-scored across blocks, then linearly combined):
      neg_slack : -(due - release - proc). Tight deadlines are most critical.
      geom      : footprint area. Bulky blocks are spatially scarce.
      crane     : layer count. Tall blocks sweep more corridor on entry/exit.
      work      : workload. Heavy blocks dominate a bay's capacity.
      pref      : preference concentration. A block that strongly wants one bay
                  has little placement freedom.
    `weights` selects the combination; slack dominates by default because on the
    target cell Z1 (tardiness) is ~87% of the objective.
    """
    blocks = prob_info["blocks"]
    infos: list[BlockInfo] = []
    for bid, blk in enumerate(blocks):
        r, d, p = blk["release_time"], blk["due_date"], blk["processing_time"]
        prefs = blk["bay_preferences"]
        foot_areas = []
        max_layers = 0
        for oi in range(len(blk["shape"])):
            layers = [l for l in blk["shape"][oi]["layers"] if l]
            max_layers = max(max_layers, len(layers))
            if layers:
                foot_areas.append(_poly_area(layers[0]))
        pmax = max(prefs)
        pmean = sum(prefs) / len(prefs)
        infos.append(BlockInfo(
            bid=bid, release=r, due=d, proc=p,
            workload=blk["workload"],
            slack=d - r - p,
            foot_area=min(foot_areas) if foot_areas else 0.0,
            n_layers=max_layers,
            pref_conc=pmax - pmean,
        ))

    neg_slack = _zscore([-float(i.slack) for i in infos])
    geom = _zscore([i.foot_area for i in infos])
    crane = _zscore([float(i.n_layers) for i in infos])
    work = _zscore([i.workload for i in infos])
    pref = _zscore([i.pref_conc for i in infos])

    w_slack = weights.get("slack", 3.0)
    w_geom = weights.get("geom", 1.0)
    w_crane = weights.get("crane", 1.0)
    w_work = weights.get("work", 0.5)
    w_pref = weights.get("pref", 0.5)
    for k, info in enumerate(infos):
        info.crit = (w_slack * neg_slack[k] + w_geom * geom[k]
                     + w_crane * crane[k] + w_work * work[k] + w_pref * pref[k])
    return infos


def _poly_area(verts: list) -> float:
    n = len(verts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = verts[i]
        x2, y2 = verts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


# ---------------------------------------------------------------------------
# Placement (backward reservation + forward fill)
# ---------------------------------------------------------------------------

@dataclass
class Placement:
    bid: int
    bay_id: int
    x: int
    y: int
    orient_idx: int
    entry: int
    exit_t: int


def _pref_penalty(prob_info: dict, bid: int, bay_id: int) -> float:
    prefs = prob_info["blocks"][bid]["bay_preferences"]
    return max(prefs) - prefs[bay_id]


def _ontime_key(tie_break: str, entry: int, pref_pen: float, x: int, y: int) -> tuple:
    """Selection key among on-time reservation placements (smaller wins)."""
    if tie_break == "pref":
        return (pref_pen, -entry, y, x)
    if tie_break == "earliest":
        return (entry, pref_pen, y, x)
    return (-entry, pref_pen, y, x)  # "latest": prefer largest entry


def _scan_reservation_ontime(prob_info: dict, bid: int, bay_id: int, st: BayState,
                             r: int, p: int, hi_on_time: int, pos_cap: int,
                             tie_break: str, on_time: list) -> None:
    """Append on-time LATEST-slot placements for this block in one bay."""
    if hi_on_time < r:
        return
    blk_data = prob_info["blocks"][bid]
    pref_pen = _pref_penalty(prob_info, bid, bay_id)
    for oi in range(len(blk_data["shape"])):
        blk_bb = _block_bbox(blk_data, oi)
        positions = _candidate_positions(st.bay.width, st.bay.height, st.placed, blk_bb)
        for (x, y) in positions[:pos_cap]:
            new_blk = Block(block_id=bid, block_data=blk_data, x=x, y=y, orient_idx=oi)
            entry, exit_t = find_latest_slot(
                new_blk, st.bay, st.placed, st.sched, r, p, hi_on_time)
            if entry is not None:
                on_time.append((_ontime_key(tie_break, entry, pref_pen, x, y),
                                Placement(bid, bay_id, x, y, oi, entry, exit_t)))


def _scan_reservation_fallback(prob_info: dict, bid: int, bay_id: int, st: BayState,
                               r: int, p: int, pos_cap: int, any_feasible: list) -> None:
    """Append earliest-feasible (any-time) placements -- the tardy fallback used
    only when the block has no on-time slot anywhere (computed lazily)."""
    blk_data = prob_info["blocks"][bid]
    for oi in range(len(blk_data["shape"])):
        blk_bb = _block_bbox(blk_data, oi)
        positions = _candidate_positions(st.bay.width, st.bay.height, st.placed, blk_bb)
        for (x, y) in positions[:pos_cap]:
            new_blk = Block(block_id=bid, block_data=blk_data, x=x, y=y, orient_idx=oi)
            e_entry, e_exit = find_earliest_slot(new_blk, st.bay, st.placed, st.sched, r, p)
            if e_entry is not None:
                any_feasible.append(
                    (e_exit, Placement(bid, bay_id, x, y, oi, e_entry, e_exit)))


def place_reservation_block(prob_info: dict,
                            info: BlockInfo,
                            states: list[BayState],
                            pos_cap: int,
                            tie_break: str) -> Placement | None:
    """Place one critical block at its LATEST on-time crane-feasible slot.

    Searches every bay / orientation and up to `pos_cap` bottom-left candidate
    positions, computing the latest feasible on-time entry for each. Among all
    on-time-feasible placements it selects one by `tie_break`:
      "latest"  : maximize entry (free the early corridor for easy blocks),
                  then minimize preference penalty, then pack low.
      "pref"    : minimize preference penalty first, then latest entry.
      "earliest": minimize entry (reserve early) -- a control variant.
    If no on-time slot exists anywhere, falls back to the earliest feasible slot
    (minimizing this block's own tardiness) so the corridor is still reserved.
    Returns None only if the block cannot be crane-placed at any time anywhere.
    """
    r, p = info.release, info.proc
    hi_on_time = info.due - p  # latest on-time entry; < r when intrinsically tardy

    on_time: list[tuple[tuple, Placement]] = []
    for bay_id in range(len(states)):
        _scan_reservation_ontime(prob_info, info.bid, bay_id, states[bay_id],
                                 r, p, hi_on_time, pos_cap, tie_break, on_time)
    if on_time:
        on_time.sort(key=lambda t: t[0])
        return on_time[0][1]

    # No on-time slot anywhere: fall back to earliest feasible (least tardy).
    any_feasible: list[tuple[int, Placement]] = []
    for bay_id in range(len(states)):
        _scan_reservation_fallback(prob_info, info.bid, bay_id, states[bay_id],
                                   r, p, pos_cap, any_feasible)
    if any_feasible:
        any_feasible.sort(key=lambda t: t[0])
        return any_feasible[0][1]
    return None


def place_forward_block(prob_info: dict,
                        bid: int,
                        states: list[BayState],
                        pos_cap: int,
                        w1: float, w2: float, w3: float,
                        bay_weights: list[float]) -> Placement | None:
    """Place one block at its EARLIEST feasible slot, best (bay, orient, pos) by
    the baseline placement score. Ordinary greedy fill for non-reserved blocks."""
    blk_data = prob_info["blocks"][bid]
    r, p = blk_data["release_time"], blk_data["processing_time"]
    due = blk_data["due_date"]
    workload = blk_data["workload"]

    best_score = math.inf
    best_pl: Placement | None = None
    for bay_id in range(len(states)):
        st = states[bay_id]
        bay = st.bay
        pref_pen = _pref_penalty(prob_info, bid, bay_id)
        for oi in range(len(blk_data["shape"])):
            blk_bb = _block_bbox(blk_data, oi)
            positions = _candidate_positions(bay.width, bay.height, st.placed, blk_bb)
            for (x, y) in positions[:pos_cap]:
                new_blk = Block(block_id=bid, block_data=blk_data, x=x, y=y, orient_idx=oi)
                entry, exit_t = find_earliest_slot(
                    new_blk, bay, st.placed, st.sched, r, p)
                if entry is None:
                    continue
                tard = max(0, exit_t - due)
                new_load = st.load + workload
                new_obj2 = max(
                    (abs(bay_weights[bay_id] * new_load - bay_weights[j] * states[j].load)
                     for j in range(len(states)) if j != bay_id),
                    default=0.0)
                top_y = y + (blk_bb[3] - blk_bb[1])
                score = (w1 * tard + w2 * new_obj2 + w3 * pref_pen + 1e-4 * top_y)
                if score < best_score:
                    best_score = score
                    best_pl = Placement(bid, bay_id, x, y, oi, entry, exit_t)
    return best_pl


def construct(prob_info: dict,
              frac: float,
              crit_weights: dict,
              tie_break: str = "latest",
              pos_cap: int = 24) -> tuple[dict, dict]:
    """Build one complete solution: reserve the top `frac` critical blocks
    backward, then fill the rest forward. Returns (solution, meta).

    meta carries the diagnostics the promotion decision needs: reserved-block
    count and on-time rate, plus the reservation ids for beam-diversity checks.
    frac == 0.0 is the pure-forward control (isolates the reservation effect
    from forward-placer quality).
    """
    bays_data = prob_info["bays"]
    blocks_data = prob_info["blocks"]
    n_bays = len(bays_data)
    n_blocks = len(blocks_data)
    w = prob_info.get("weights", {})
    w1, w2, w3 = w.get("w1", 1.0), w.get("w2", 1.0), w.get("w3", 1.0)

    bay_areas = [b["width"] * b["height"] for b in bays_data]
    avg_area = sum(bay_areas) / n_bays
    bay_weights = [avg_area / a for a in bay_areas]

    states = [BayState(Bay.from_dict(bays_data[j], j)) for j in range(n_bays)]

    infos = rank_blocks(prob_info, crit_weights)
    order = sorted(range(n_blocks), key=lambda b: -infos[b].crit)
    n_reserve = int(round(frac * n_blocks))
    reserve_ids = order[:n_reserve]
    info_by_id = {i.bid: i for i in infos}

    verbose = os.environ.get("OGC_BR_VERBOSE", "0") == "1"
    placements: dict[int, Placement] = {}
    reserved_ontime = 0

    # -- Backward reservation: descending due date (place tightest-deadline
    #    critical blocks last so earlier reservations don't box them out). --
    for k, bid in enumerate(sorted(reserve_ids, key=lambda b: -blocks_data[b]["due_date"])):
        pl = place_reservation_block(prob_info, info_by_id[bid], states, pos_cap, tie_break)
        if verbose and k % 20 == 0:
            print(f"  [reserve {k}/{n_reserve}]", flush=True)
        if pl is None:
            continue  # left for the forward pass to force in
        placements[bid] = pl
        states[pl.bay_id].add(
            Block(block_id=bid, block_data=blocks_data[bid], x=pl.x, y=pl.y, orient_idx=pl.orient_idx),
            pl.entry, pl.exit_t, blocks_data[bid]["workload"])
        if pl.exit_t <= blocks_data[bid]["due_date"]:
            reserved_ontime += 1
    if verbose:
        print(f"  [reserve done: {reserved_ontime}/{n_reserve} on-time]", flush=True)

    # -- Forward fill: remaining blocks by EDD (due_date, proc), earliest slot. --
    remaining = [b for b in range(n_blocks) if b not in placements]
    remaining.sort(key=lambda b: (blocks_data[b]["due_date"], blocks_data[b]["processing_time"]))
    for k, bid in enumerate(remaining):
        if verbose and k % 50 == 0:
            print(f"  [forward {k}/{len(remaining)}]", flush=True)
        pl = place_forward_block(prob_info, bid, states, pos_cap, w1, w2, w3, bay_weights)
        if pl is None:
            continue  # unplaced -> solution will be Stage-1 infeasible; caller reports it
        placements[bid] = pl
        states[pl.bay_id].add(
            Block(block_id=bid, block_data=blocks_data[bid], x=pl.x, y=pl.y, orient_idx=pl.orient_idx),
            pl.entry, pl.exit_t, blocks_data[bid]["workload"])

    assignments = [
        {"block_id": pl.bid, "bay_id": pl.bay_id, "x": pl.x, "y": pl.y,
         "orient_idx": pl.orient_idx, "entry_time": pl.entry, "exit_time": pl.exit_t}
        for pl in placements.values()
    ]
    solution = {"operations": _build_operations(assignments)}
    meta = {
        "n_reserve": n_reserve,
        "n_placed": len(placements),
        "reserved_ontime": reserved_ontime,
        "reserved_ontime_rate": (reserved_ontime / n_reserve) if n_reserve else 1.0,
        "reserve_ids": reserve_ids,
    }
    return solution, meta
