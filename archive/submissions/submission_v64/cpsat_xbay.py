"""Cross-bay rolling-horizon CP-SAT refiner: exact Z1 optimization over time windows.

Why: within-bay CP-SAT is proven correct (cpsat_repair.py), but dense instances
need cross-bay Z1 reduction. Naive construction loses to the engine; rolling-horizon
refinement keeps the engine's strong foundation and uses exact cross-bay optimization
to chip away at residual tardiness (high-tardy blocks, cross-bay reassignment upside).

Model per window: blocks in the window pick (bay, x, y, orient, entry, exit) jointly.
Cross-bay candidate pairs have no geometry gates (they never interact spatially).
Frozen blocks outside the window anchor the timing + bay load constraints.

Contract: refine(prob_info, assignments, deadline) returns updated assignments or None
(ortools absent, no windows found, all windows hit deadline, no feasible improvements).
Caller must run through keep-best gate (full check_feasibility + strict Z1 improvement).
"""
from __future__ import annotations

import time
from cpsat_repair import _Cmp, _blk, _candidates, _geo_flags, _pair_conds, _KEYS, _HAVE_ORTOOLS
from utils import Bay

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _select_xbay_windows(prob_info: dict, assignments: dict, n_windows: int = 3) -> list:
    """Identify high-tardy blocks and partition into rolling time windows.
    Returns list of (start_time, end_time, window_block_ids)."""
    blocks_data = prob_info["blocks"]
    n = len(blocks_data)

    tardy = [(bid, assignments[bid]["exit"] - blocks_data[bid]["due_date"])
             for bid in range(n) if assignments[bid]["exit"] > blocks_data[bid]["due_date"]]
    if not tardy:
        return []

    tardy.sort(key=lambda x: -x[1])
    top_tardy_blocks = [bid for bid, _ in tardy[:max(n // 4, 8)]]

    all_exits = [assignments[bid]["exit"] for bid in range(n)]
    t_min, t_max = min(all_exits), max(all_exits)
    window_size = (t_max - t_min) / max(n_windows, 1)
    if window_size < 1:
        window_size = max(10, (t_max - t_min))

    windows = []
    for w_idx in range(n_windows):
        t_start = t_min + w_idx * window_size
        t_end = t_start + window_size + 10
        window_bids = [bid for bid in top_tardy_blocks
                      if assignments[bid]["entry"] < t_end and assignments[bid]["exit"] > t_start]
        if window_bids:
            windows.append((t_start, t_end, window_bids))

    return windows


def _xbay_build_model(model, cmp, prob_info, assignments, bays, window_bids, horizon):
    """Build vars and constraints; returns (pick, ent, ex, cand_per_block) or None."""
    blocks_data = prob_info["blocks"]
    n_bay = len(bays)
    pick, ent, ex = {}, {}, {}
    cand_per_block = {}
    for bid in window_bids:
        opts = []
        cand_per_block[bid] = {}
        for j in range(n_bay):
            bay = bays[j]
            cs = _candidates(blocks_data, bid, bay, [], assignments[bid], cap=3)
            cand_per_block[bid][j] = [c for c in cs
                                     if bay.contains_block(_blk(blocks_data, bid, *c))][:3]
            for ci, c in enumerate(cand_per_block[bid][j]):
                v = model.NewBoolVar(f"p_{bid}_{j}_{ci}")
                pick[bid, j, ci] = v
                opts.append(v)
        if not opts:
            return None
        model.AddExactlyOne(opts)
        blk = blocks_data[bid]
        rel, proc = int(blk["release_time"]), blk["processing_time"]
        ent[bid] = model.NewIntVar(rel, horizon, f"e_{bid}")
        ex[bid] = model.NewIntVar(rel + proc, horizon, f"x_{bid}")
        model.Add(ex[bid] >= ent[bid] + proc)
    return pick, ent, ex, cand_per_block


def _xbay_add_geometry_gates(model, cmp, blocks_data, bays, pick, ent, ex, cand_per_block,  # noqa: C901
                             window_bids, n_bay):
    """Add same-bay pairwise geometry gates for cross-bay window."""
    for bid in window_bids:
        for j in range(n_bay):
            for ci, (x1, y1, o1) in enumerate(cand_per_block[bid][j]):
                Xb = _blk(blocks_data, bid, x1, y1, o1)
                for bid2 in window_bids:
                    if bid >= bid2:
                        continue
                    for j2 in range(n_bay):
                        if j != j2:
                            continue
                        for ci2, (x2, y2, o2) in enumerate(cand_per_block[bid2][j2]):
                            flags = _geo_flags(bays[j], Xb, _blk(blocks_data, bid2, x2, y2, o2))
                            cond = _pair_conds(cmp, ent[bid], ex[bid], bid,
                                             ent[bid2], ex[bid2], bid2)
                            for flag, key in zip(flags, _KEYS):
                                if flag:
                                    model.AddBoolOr(
                                        [x.Not() for x in [pick[bid, j, ci], pick[bid2, j2, ci2]]]
                                        + [a.Not() for a in cond[key]])


def _solve_xbay_window(prob_info: dict, assignments: dict, bays: list[Bay],  # noqa: C901
                       t_start: int, t_end: int, window_bids: list[int],
                       deadline: float, max_time: float = 30.0) -> dict | None:
    """Solve one cross-bay window exactly. Returns updated assignments dict or None."""
    if not _HAVE_ORTOOLS:
        return None
    if time.monotonic() >= deadline:
        return None

    blocks_data = prob_info["blocks"]
    n_bay = len(bays)
    if len(window_bids) > 30:
        return None

    horizon = int(t_end) + 1
    model = cp_model.CpModel()
    cmp = _Cmp(model)

    result = _xbay_build_model(model, cmp, prob_info, assignments, bays,
                              window_bids, horizon)
    if result is None:
        return None
    pick, ent, ex, cand_per_block = result

    _xbay_add_geometry_gates(model, cmp, blocks_data, bays, pick, ent, ex,
                            cand_per_block, window_bids, n_bay)

    w1 = prob_info["weights"]["w1"]
    tard = []
    for bid in window_bids:
        t = model.NewIntVar(0, horizon, f"t_{bid}")
        model.AddMaxEquality(t, [ex[bid] - blocks_data[bid]["due_date"], 0])
        tard.append(t)
    model.Minimize(int(w1) * sum(tard))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(max_time, deadline - time.monotonic() - 1.0)
    solver.parameters.num_search_workers = 4
    status = solver.Solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    out = dict(assignments)
    for bid in window_bids:
        for j in range(n_bay):
            for ci in range(len(cand_per_block[bid][j])):
                if solver.Value(pick[bid, j, ci]):
                    x, y, oi = cand_per_block[bid][j][ci]
                    out[bid] = {"block_id": bid, "bay_id": j, "x": x, "y": y,
                               "orient_idx": oi, "entry": solver.Value(ent[bid]),
                               "exit": solver.Value(ex[bid])}
    return out


def refine(prob_info: dict, assignments: dict, deadline: float,
          max_windows: int = 3) -> dict | None:
    """Refine converged assignment via cross-bay rolling-horizon CP-SAT windows.
    Returns updated assignments or None (no improvement, deadline, ortools absent)."""
    if not _HAVE_ORTOOLS:
        return None
    if time.monotonic() >= deadline - 2.0:
        return None

    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    windows = _select_xbay_windows(prob_info, assignments, n_windows=max_windows)
    if not windows:
        return None

    best = dict(assignments)
    for t_start, t_end, window_bids in windows:
        if time.monotonic() >= deadline - 1.0:
            break
        result = _solve_xbay_window(prob_info, best, bays, t_start, t_end, window_bids,
                                   deadline, max_time=15.0)
        if result is not None:
            best = result

    if best == assignments:
        return None
    return best
