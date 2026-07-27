"""Multi-bay joint CP-SAT window model: shared machinery for solving a set of
blocks' (bay, x, y, orient, entry, exit) jointly under the validated pairwise
crane/collision encoding.

Extracted from research/claude_rolling_horizon/rolling_construct.py -- that
module's own rolling-horizon FROM-EMPTY construction driver (construct(),
_greedy_place, _active_frozen, _run_window, etc.) was tested and found dead
(22x worse than baseline, see ogc2026_rolling_horizon_cpsat_dead memory); only
the window-model-building machinery below survives into production, reused by
_large_repair.py's repair pass on an ALREADY-CONVERGED incumbent instead.

Reuses the validated pairwise crane/collision CP-SAT encoding from
cpsat_repair.py (proven correct against the grader's exact Stage-5
chronological replay, including its id-based tie-break at coincident
entry/exit times) -- never re-derived from scratch.
"""
from __future__ import annotations

import baseline_greedy as bg
from cpsat_repair import _Cmp, _blk, _gate, _geo_flags, _pair_conds, _HAVE_ORTOOLS, _KEYS

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _block_candidates(blocks_data, bid, bay, frozen_blocks, cap):
    """Bay-valid (x, y, orient) placements for block bid, generated the same
    way the project's validated greedy/repair tools do (bg._candidate_positions
    against the blocks currently occupying the bay)."""
    out = []
    seen = set()
    for oi in range(len(blocks_data[bid]["shape"])):
        bb = bg._block_bbox(blocks_data[bid], oi)
        if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key in seen:
                continue
            blk = _blk(blocks_data, bid, px, py, oi)
            if bay.contains_block(blk):
                seen.add(key)
                out.append(key)
            if len(out) >= cap:
                return out
    return out


def _add_window_vars(model, blocks_data, window, cand, nb, horizon):
    """Pick/entry/exit vars for a window. Returns None if any block has no
    candidate anywhere (caller falls back / rejects)."""
    pick, ent, ex = {}, {}, {}
    for b in window:
        opts = []
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                v = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                pick[b, j, ci] = v
                opts.append(v)
        if not opts:
            return None
        model.AddExactlyOne(opts)
        rel, proc = blocks_data[b]["release_time"], blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    return pick, ent, ex


def _gate_frozen_pair(model, cmp, blocks_data, bay, cand_bj, pick, ent, ex, b, j, frozen_j):
    for fb, Fb, ef, xf in frozen_j:
        cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
        for ci, (x1, y1, o1) in enumerate(cand_bj):
            flags = _geo_flags(bay, _blk(blocks_data, b, x1, y1, o1), Fb)
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci]], cond[key])


def _gate_window_pair(model, cmp, blocks_data, bay, cand_bj, cand_cj, pick, ent, ex, b, c, j):
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for ci, (x1, y1, o1) in enumerate(cand_bj):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for ck, (x2, y2, o2) in enumerate(cand_cj):
            flags = _geo_flags(bay, Xb, _blk(blocks_data, c, x2, y2, o2))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci], pick[c, j, ck]], cond[key])


def _add_window_gates(model, cmp, blocks_data, bays, window, frozen_by_bay, cand, pick, ent, ex):
    for j in range(len(bays)):
        for bi, b in enumerate(window):
            if not cand[b][j]:
                continue
            _gate_frozen_pair(model, cmp, blocks_data, bays[j], cand[b][j],
                              pick, ent, ex, b, j, frozen_by_bay[j])
            for c in window[bi + 1:]:
                if not cand[c][j]:
                    continue
                _gate_window_pair(model, cmp, blocks_data, bays[j], cand[b][j],
                                  cand[c][j], pick, ent, ex, b, c, j)


def _add_window_objective(model, blocks_data, window, cand, pick, ent, ex, nb, horizon, w1, w3):
    tard, pref_terms = [], []
    for b in window:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - int(blocks_data[b]["due_date"]), 0])
        tard.append(t)
        pref = blocks_data[b]["bay_preferences"]
        smax = max(pref)
        for j in range(nb):
            pen = smax - pref[j]
            if pen:
                for ci in range(len(cand[b][j])):
                    pref_terms.append(pen * pick[b, j, ci])
    model.Minimize(int(w1) * sum(tard) + int(w3) * sum(pref_terms))


def _extract_window_solution(solver, window, cand, pick, nb, ent, ex):
    out = {}
    for b in window:
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                if solver.Value(pick[b, j, ci]):
                    x, y, oi = cand[b][j][ci]
                    out[b] = {"block_id": b, "bay_id": j, "x": x, "y": y,
                             "orient_idx": oi, "entry": solver.Value(ent[b]),
                             "exit": solver.Value(ex[b])}
    return out


def _build_window_model(blocks_data, bays, window, frozen_by_bay, cand, horizon, w1, w3):
    nb = len(bays)
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    built = _add_window_vars(model, blocks_data, window, cand, nb, horizon)
    if built is None:
        return None
    pick, ent, ex = built
    _add_window_gates(model, cmp, blocks_data, bays, window, frozen_by_bay, cand, pick, ent, ex)
    _add_window_objective(model, blocks_data, window, cand, pick, ent, ex, nb, horizon, w1, w3)
    return model, pick, ent, ex


def _solve_window(blocks_data, bays, window, frozen_by_bay, cand, horizon,
                  cpsat_t, w1, w3):
    """CP-SAT solve for one window: each block jointly picks (bay, x, y,
    orient) + entry/exit, gated against other window blocks (same bay) and
    against frozen blocks (same bay) via the validated pairwise crane/
    collision encoding. Minimizes tardiness + preference penalty (Z2/bay-load
    balance is left out of the exact objective -- it can't be computed
    correctly from a partial window)."""
    built = _build_window_model(blocks_data, bays, window, frozen_by_bay, cand, horizon, w1, w3)
    if built is None:
        return None
    model, pick, ent, ex = built

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return _extract_window_solution(solver, window, cand, pick, len(bays), ent, ex)
