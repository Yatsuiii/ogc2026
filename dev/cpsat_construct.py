"""Rolling-horizon CP-SAT construction -- the rebuild's first milestone.

Instead of greedy construction + local search (which lands in a strong-but-fixed local optimum, see
ogc2026-xbay-killgate), BUILD the solution window-by-window, each batch of blocks placed
JOINTLY-optimally by CP-SAT given the already-placed blocks (frozen). The hope: optimization-first
construction reaches a better BASIN than greedy. Reuses the feasibility-proven cross-bay window solve
(xbay_repair._solve_window_xbay); the new part is the driver + fresh (no-current-placement) candidates
+ a guaranteed-feasible sequential fallback for windows CP-SAT can't place in time.

Run via dev/construct_probe.py.
"""
from __future__ import annotations

import math
import time

import baseline_greedy as bg
import myalgorithm as M
import xbay_repair as X
from cpsat_repair import _blk
from utils import Bay


def _frozen_from_placed(placed, blocks_data, bays):
    fbb = {j: [] for j in range(len(bays))}
    for bid, a in placed.items():
        fbb[a["bay_id"]].append(
            (bid, _blk(blocks_data, bid, a["x"], a["y"], a["orient_idx"]), a["entry"], a["exit"]))
    return fbb


def _construct_candidates(blocks_data, bid, bays, frozen_by_bay, cands):
    """Fresh cross-bay (bay_j, x, y, oi) candidates for an unplaced block -- positions in EVERY bay,
    screened by that bay's frozen blocks. No current-placement entry (construction places from scratch)."""
    out = []
    seen = set()
    per_bay = max(2, cands // max(1, len(bays)))
    for bj in range(len(bays)):
        bay = bays[bj]
        frozen_blocks = [f[1] for f in frozen_by_bay.get(bj, [])]
        got = 0
        for oi in range(len(blocks_data[bid]["shape"])):
            bb = bg._block_bbox(blocks_data[bid], oi)
            if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
                continue
            for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
                key = (bj, int(px), int(py), oi)
                if key not in seen and bay.contains_block(_blk(blocks_data, bid, px, py, oi)):
                    seen.add(key)
                    out.append(key)
                    got += 1
                if got >= per_bay:
                    break
            if got >= per_bay:
                break
    return out


def _fits(blocks_data, bid, bay):
    """First orientation (oi, x, y) that fits the block's bbox inside bay at the origin, or None."""
    for oi in range(len(blocks_data[bid]["shape"])):
        lx, ly, hx, hy = bg._block_bbox(blocks_data[bid], oi)
        x, y = math.ceil(-lx - 1e-9), math.ceil(-ly - 1e-9)
        if x + (hx - lx) <= bay.width + 1e-9 and y + (hy - ly) <= bay.height + 1e-9:
            return oi, int(x), int(y)
    return None


def _seq_fallback(window, blocks_data, bays, placed):
    """Guaranteed-feasible: place each window block ALONE, sequentially after the current max exit
    (one block ever present in that interval -> trivially feasible). Used when CP-SAT can't place a
    window in time. High tardiness, so CP-SAT is preferred; this just keeps construction total."""
    cursor = max((a["exit"] for a in placed.values()), default=0)
    for bid in window:
        bd = blocks_data[bid]
        spot = next((( j,) + f for j in range(len(bays)) for f in [_fits(blocks_data, bid, bays[j])] if f), None)
        bj, oi, x, y = spot if spot else (0, 0, 0, 0)
        entry = max(int(bd["release_time"]), cursor)
        exit_t = entry + max(int(bd["processing_time"]), 1)
        cursor = exit_t
        placed[bid] = {"block_id": bid, "bay_id": bj, "x": x, "y": y,
                       "orient_idx": oi, "entry": entry, "exit": exit_t}


def construct(prob_info, budget, win=10, cands=12, cpsat_t=15.0, order_mode="release"):
    """Build a full solution by rolling CP-SAT over ordered windows. Returns (solution,
    stats) where stats = (n_windows, n_cpsat, n_fallback).

    order_mode="release": strict release-time batching (the original, MYOPIC baseline --
    a block with a tight deadline that releases slightly after its neighbors gets stuck
    behind them with no chance to reserve space/position early).
    order_mode="edd": earliest-due-date-adjusted (due_date - processing_time), the standard
    tardiness-minimizing dispatch heuristic. Window ORDER only controls which blocks get
    position priority (become "frozen" obstacles first) -- the CP-SAT model still enforces
    entry_time >= release_time regardless of batching order, so this is a pure re-prioritization,
    not a correctness change."""
    bd = prob_info["blocks"]
    n = len(bd)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    if order_mode == "edd":
        order = sorted(range(n),
                       key=lambda i: (bd[i]["due_date"] - bd[i]["processing_time"],
                                      bd[i]["release_time"]))
    else:
        order = sorted(range(n), key=lambda i: bd[i]["release_time"])
    horizon = max(b["due_date"] for b in bd) + sum(b["processing_time"] for b in bd)
    placed: dict = {}
    deadline = time.monotonic() + budget
    n_win = n_cp = n_fb = 0
    i = 0
    while i < n:
        window = order[i:i + win]
        i += win
        n_win += 1
        frozen_by_bay = _frozen_from_placed(placed, bd, bays)
        sol = None
        if time.monotonic() < deadline:
            cand = {b: _construct_candidates(bd, b, bays, frozen_by_bay, cands) for b in window}
            if all(cand[b] for b in window):
                sol = X._solve_window_xbay(prob_info, bd, bays, window, frozen_by_bay, cand,
                                           horizon, min(cpsat_t, deadline - time.monotonic()))
        if sol is not None and len(sol) == len(window):
            for b, (bj, x, y, oi, e, xx) in sol.items():
                placed[b] = {"block_id": b, "bay_id": bj, "x": x, "y": y,
                             "orient_idx": oi, "entry": e, "exit": xx}
            n_cp += 1
        else:
            _seq_fallback(window, bd, bays, placed)
            n_fb += 1
    return {"operations": M._build_operations(placed)}, (n_win, n_cp, n_fb)
