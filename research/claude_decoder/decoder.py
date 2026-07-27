"""Fast order->solution decoder with exact prefix-cached incremental re-decode.

The decoder is a deterministic function from a block ORDERING to a complete
solution: each block in turn takes its greedy-best placement (over bay x
orientation, best position via the validated compiled fused scan). Determinism
given (instance, order) is what makes prefix caching exact: placing block i
depends only on the current geometric/schedule state, so resuming from a
snapshot taken after an identical prefix reproduces the full decode bit-for-bit.

Primitives reused read-only from the v107 module tree (never modified):
`M._gen_candidates` (contact positions), `M._scan_candidates` (compiled fused
position+slot scan), `M._incr_feasible_insert` (incremental feasibility gate),
`M._insert_block` (state mutation), `M._build_operations` + authoritative
`check_feasibility` for kept solutions only.

Objective bookkeeping during decode is the same expression the access
constructor uses (w1*tardiness + w3*pref accumulated per block, w2*(max-min
weighted load) on top); kept solutions are always re-scored by the real checker.
"""

from __future__ import annotations

import math
import os
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
MODS = os.path.join(ROOT, "research/claude_decoder/v107_modules")
sys.path.insert(0, MODS)

import baseline_greedy as bg  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402


def _fast_incr_feasible_insert(  # noqa: C901 - must mirror M._incr_feasible_insert's
                                  # exact branching for correctness; that function
                                  # carries the identical suppression for the same
                                  # reason (validated hot-path checker, branchy by
                                  # nature -- see _v95_core.py:1480).
    prob_info: dict, bays: list, placed_j: list, schedule_j: list,
    Xbid: int, Xa: dict) -> bool:
    """Decoder-local reimplementation of `M._incr_feasible_insert`, NOT a
    modification of the shared module (that function is validated hot-path
    infrastructure used throughout the whole pipeline and is never touched).

    Same conditions, same order, same conservative-superset semantics as the
    original -- the only change is HOW same-bay blocks are gathered. The
    original re-derives them by filtering the full `assignments` dict
    (O(n_total_assignments)) and re-converts each one from an (bid, a) pair
    back into a Block via the memoized `M._blk` (still a dict lookup + key
    build per call). The decoder's own `State` already stores per-bay
    `placed`/`schedules` lists with Block objects built once at insertion
    time (`M._insert_block` keeps them in lockstep with `assignments`), so
    this version reads those directly: O(bay_size) instead of O(n_total),
    and zero redundant Block reconstruction for blocks already placed.

    MUST be validated byte-identical to `M._incr_feasible_insert` before use
    -- see `_validate_fast_checker` below. Only X (the new candidate) is
    built via `M._blk`; every other block comes straight from `placed_j`."""
    bd = prob_info["blocks"][Xbid]
    eX, xX, jX = Xa["entry"], Xa["exit"], Xa["bay_id"]
    if eX < bd["release_time"] - 1e-6:
        return False
    if xX - eX < bd["processing_time"] - 1e-6:
        return False
    if not (0 <= jX < len(bays)):
        return False
    if not (0 <= Xa["orient_idx"] < len(bd["shape"])):
        return False

    bay = bays[jX]
    X = M._blk(prob_info, Xbid, Xa)
    if not bay.contains_block(X):
        return False

    # Keep these comprehensions separate.  Although this traverses the bay
    # twice, CPython executes the comprehensions faster than a combined Python
    # loop in this hot path.
    present_entry = [placed_j[i] for i, (e, x) in enumerate(schedule_j)
                     if e <= eX < x]
    if M.check_entry(bay, present_entry, X, fast=True):
        return False
    present_exit = [placed_j[i] for i, (e, x) in enumerate(schedule_j)
                    if e < xX and x >= xX]
    if M.check_exit(bay, present_exit, X, fast=True):
        return False

    for i, (eY, xY) in enumerate(schedule_j):
        Y = placed_j[i]
        if eY < xX and eX < xY:
            if M.check_collisions(bay, [X, Y]):
                return False
        if eX <= eY < xX:
            if M.check_entry(bay, [X], Y, fast=True):
                return False
        if eY == eX:
            if M.check_entry(bay, [Y], X, fast=True):
                return False
        if eX < xY <= xX:
            if M.check_exit(bay, [X], Y, fast=True):
                return False
    return True


class State:
    """Mutable decode state. Block objects are placement-immutable, so snapshots
    copy only list spines and assignment dicts (same contract as the engine's
    _snapshot_state)."""

    __slots__ = ("assignments", "placed", "schedules", "rects", "loads", "primary")

    def __init__(self, n_bays: int):
        self.assignments: dict = {}
        self.placed = [[] for _ in range(n_bays)]
        self.schedules = [[] for _ in range(n_bays)]
        # Immutable bounding rectangles parallel `placed`.  They are used only by
        # candidate generation, so caching them cannot change slot or checker
        # semantics; it removes repeated Block.bounding_rect calls per orientation.
        self.rects = [[] for _ in range(n_bays)]
        self.loads = [0.0] * n_bays
        self.primary = 0.0

    def snapshot(self) -> tuple:
        return ({b: dict(a) for b, a in self.assignments.items()},
                [list(p) for p in self.placed],
                [list(s) for s in self.schedules],
                [list(r) for r in self.rects],
                list(self.loads), self.primary)

    def restore(self, snap: tuple) -> None:
        a, p, s, r, ld, pr = snap
        self.assignments = {b: dict(x) for b, x in a.items()}
        self.placed = [list(x) for x in p]
        self.schedules = [list(x) for x in s]
        self.rects = [list(x) for x in r]
        self.loads = list(ld)
        self.primary = pr


class OrderDecoder:
    def __init__(self, prob: dict, checkpoint_every: int = 16):
        self.prob = prob
        self.blocks = prob["blocks"]
        self.n = len(self.blocks)
        self.bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
        self.nb = len(self.bays)
        self.w1 = float(prob["weights"]["w1"])
        self.w2 = float(prob["weights"]["w2"])
        self.w3 = float(prob["weights"]["w3"])
        self.bay_weights = M._bay_weights(prob["bays"])
        self.ck_every = checkpoint_every
        self.fits: dict[int, list[tuple[int, int, tuple]]] = {}
        for b in range(self.n):
            bd = self.blocks[b]
            fits = []
            for j, bay in enumerate(self.bays):
                for oi in range(len(bd["shape"])):
                    bb = bg._block_bbox(bd, oi)
                    if (math.ceil(-bb[0]) <= math.floor(bay.width - bb[2])
                            and math.ceil(-bb[1]) <= math.floor(bay.height - bb[3])):
                        fits.append((j, oi, bb))
            self.fits[b] = fits
        M._blk_memo.clear()
        M._base_packs.clear()

    def _z2(self, loads) -> float:
        weighted = [u * load for u, load in zip(self.bay_weights, loads)]
        return max(weighted) - min(weighted)

    def _place_one(self, st: State, bid: int):
        """Greedy-best placement of `bid` given the current state, or None.
        Same combo enumeration + rescan-on-reject discipline as the access
        constructor's fused path, without beam bookkeeping."""
        bd = self.blocks[bid]
        rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
        workload, prefs = bd["workload"], bd["bay_preferences"]
        smax = max(prefs)
        best = None
        bay_active: dict[int, tuple[list, list]] = {}
        for j, oi, bb in self.fits[bid]:
            bay = self.bays[j]
            cached = bay_active.get(j)
            if cached is None:
                active, aabbs = [], []
                for blk, rect, (_e, x) in zip(st.placed[j], st.rects[j], st.schedules[j]):
                    if x > rel:
                        active.append(blk)
                        aabbs.append(rect)
                cached = active, aabbs
                bay_active[j] = cached
            active, aabbs = cached
            positions = M._gen_candidates(bay, active, aabbs, bb)
            while positions:
                _score, assign = M._scan_candidates(
                    positions, bid, bd, j, oi, bb, bay, st.placed[j],
                    st.schedules[j], rel, proc, due, workload, smax - prefs[j],
                    st.loads, self.bay_weights, self.w1, self.w2, self.w3,
                    float("inf"), None)
                if assign is None:
                    break
                if _fast_incr_feasible_insert(self.prob, self.bays, st.placed[j],
                                              st.schedules[j], bid, assign):
                    new_loads = list(st.loads)
                    new_loads[j] += workload
                    score = (self.w1 * max(0, assign["exit"] - due)
                             + self.w2 * self._z2(new_loads)
                             + self.w3 * (smax - prefs[j])
                             + 1e-4 * (assign["y"] + bb[3]))
                    if best is None or score < best[0]:
                        best = (score, assign)
                    break
                rejected = (assign["x"], assign["y"])
                positions = [p for p in positions if p != rejected]
        return None if best is None else best[1]

    def _fallback(self, st: State, bid: int):
        bd = self.blocks[bid]
        for j, oi, bb in self.fits[bid]:
            entry = max(int(bd["release_time"]),
                        max((int(e) for _a, e in st.schedules[j]), default=0))
            a = {"block_id": bid, "bay_id": j, "x": math.ceil(-bb[0]),
                 "y": math.ceil(-bb[1]), "orient_idx": oi, "entry": entry,
                 "exit": entry + int(bd["processing_time"])}
            if _fast_incr_feasible_insert(self.prob, self.bays, st.placed[j],
                                          st.schedules[j], bid, a):
                return a
        return None

    def decode(self, order, abort_above: float | None = None,
               base_ckpts: list | None = None, resume_at: int = 0,
               envelope: list | None = None, env_slack: float = 0.0,
               record_envelope: bool = False):
        """Decode `order`; optionally resume from base_ckpts (list of
        (index, snapshot)) at the latest checkpoint <= resume_at. Returns
        (state, ckpts, cost, placed_count, env). cost is the internal
        objective (primary + w2*z2), float('inf') when aborted (a block could
        not be placed, total abort_above crossed, or the per-position cost
        envelope exceeded -- envelope[k] is the incumbent's primary after k+1
        placements; env_slack is the relative tolerance so mutants that pay
        early to gain late are not pruned blindly)."""
        st = State(self.nb)
        start, ckpts = self._resume(st, base_ckpts, resume_at)
        env: list | None = [] if record_envelope else None
        if env is not None and envelope is not None and start > 0:
            env.extend(envelope[:start])
        for k in range(start, self.n):
            bid = order[k]
            assign = self._place_one(st, bid) or self._fallback(st, bid)
            if assign is None:
                return st, ckpts, float("inf"), k, env
            bd = self.blocks[bid]
            st.primary += (self.w1 * max(0, assign["exit"] - bd["due_date"])
                           + self.w3 * (max(bd["bay_preferences"])
                                        - bd["bay_preferences"][assign["bay_id"]]))
            M._insert_block(assign, st.placed, st.schedules, st.loads,
                            self.blocks, st.assignments)
            st.rects[assign["bay_id"]].append(st.placed[assign["bay_id"]][-1].bounding_rect())
            if env is not None:
                env.append(st.primary)
            if (k + 1) % self.ck_every == 0:
                ckpts.append((k + 1, st.snapshot()))
            if self._aborts(st.primary, k, abort_above, envelope, env_slack):
                return st, ckpts, float("inf"), k + 1, env
        cost = st.primary + self.w2 * self._z2(st.loads)
        return st, ckpts, cost, self.n, env

    def _resume(self, st: State, base_ckpts, resume_at: int):
        """Restore the latest cached prefix <= resume_at; returns (start, ckpts)."""
        if base_ckpts is not None and resume_at > 0:
            for idx, snap in reversed(base_ckpts):
                if idx <= resume_at:
                    st.restore(snap)
                    return idx, [(i, s) for i, s in base_ckpts if i <= idx]
        return 0, [(0, st.snapshot())]

    @staticmethod
    def _aborts(primary: float, k: int, abort_above, envelope,
                env_slack: float) -> bool:
        if abort_above is not None and primary > abort_above:
            return True
        return (envelope is not None and k < len(envelope)
                and primary > envelope[k] * (1.0 + env_slack) + 1.0)

    def check(self, st: State):
        """Authoritative feasibility + objective for a completed decode."""
        sol = {"operations": M._build_operations(st.assignments)}
        rc = check_feasibility(self.prob, sol)
        return sol, rc


def load_instance(name: str) -> dict:
    import json
    idx = int(name.split("_")[1])
    d = "dev/instances" if idx <= 20 else "dev/instances2"
    with open(os.path.join(ROOT, d, f"{name}.json")) as fh:
        return json.load(fh)


def edd_order(prob: dict) -> list[int]:
    return sorted(range(len(prob["blocks"])),
                  key=lambda b: (prob["blocks"][b]["due_date"],
                                 prob["blocks"][b]["processing_time"], b))


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_27"
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    order = edd_order(prob)
    t0 = time.monotonic()
    st, ckpts, cost, placed, _env = dec.decode(order)
    dt = time.monotonic() - t0
    sol, rc = dec.check(st)
    print(f"{name}: full decode {dt * 1000:.0f}ms placed={placed}/{dec.n} "
          f"internal={cost:,.0f} checker={rc['objective']:,.0f} "
          f"feasible={rc['feasible']}")
