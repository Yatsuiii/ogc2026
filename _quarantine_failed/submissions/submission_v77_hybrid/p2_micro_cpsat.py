"""Small Z1=0 preference-repair CP-SAT.

This is deliberately not a whole-instance solve. It targets the P2-shaped failure
mode: a handful of high Z3-penalty blocks sit outside their preferred bay, but a
single-block relocation cannot enter that bay without evicting one or two occupants.

The model freezes every non-window block at its current placement/time. Window
blocks may choose a small set of placements across all bays, with the incumbent
placement always available. Every moved block is constrained to remain on time, so
the caller can use this only on Z1=0 incumbents. The caller still performs the full
grader-style check and strict objective gate.
"""
from __future__ import annotations

import time

import baseline_greedy as bg
from cpsat_repair import (
    _Cmp,
    _HAVE_ORTOOLS,
    _KEYS,
    _blk,
    _candidates,
    _geo_flags,
    _gate,
    _pair_conds,
)
from utils import Bay

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _pref_penalty(block, bay_id):
    prefs = block["bay_preferences"]
    return max(prefs) - prefs[bay_id]


def _offenders(blocks_data, assignments, cap):
    scored = []
    for bid, a in assignments.items():
        pen = _pref_penalty(blocks_data[bid], a["bay_id"])
        if pen > 0:
            scored.append((pen, bid))
    scored.sort(reverse=True)
    return [bid for _, bid in scored[:cap]]


def _target_bays(block, cur_bay, cap=2):
    cur_pref = block["bay_preferences"][cur_bay]
    better = [
        (pref, j)
        for j, pref in enumerate(block["bay_preferences"])
        if j != cur_bay and pref > cur_pref
    ]
    better.sort(reverse=True)
    return [j for _, j in better[:cap]]


def _blockers_for_target(blocks_data, assignments, target_bay, focus_bid, cap):
    focus = blocks_data[focus_bid]
    r0 = focus["release_time"]
    d0 = focus["due_date"]
    rows = []
    for bid, a in assignments.items():
        if bid == focus_bid or a["bay_id"] != target_bay:
            continue
        if a["exit"] <= r0 or a["entry"] >= d0:
            continue
        cur_pen = _pref_penalty(blocks_data[bid], target_bay)
        slack = blocks_data[bid]["due_date"] - a["exit"]
        # Prefer occupants that are cheap to move and have scheduling slack.
        rows.append((cur_pen, -slack, -blocks_data[bid]["workload"], bid))
    rows.sort()
    return [bid for *_, bid in rows[:cap]]


def _candidate_list(blocks_data, bid, bay, real, cap):
    opts = _candidates(blocks_data, bid, bay, [], real, cap * 2)
    out = []
    seen = set()
    for x, y, oi in opts:
        key = (int(round(x)), int(round(y)), int(oi))
        if key in seen:
            continue
        if bay.contains_block(_blk(blocks_data, bid, *key)):
            out.append(key)
            seen.add(key)
        if len(out) >= cap:
            break
    if real["bay_id"] == bay.id:
        key = (int(round(real["x"])), int(round(real["y"])), int(real["orient_idx"]))
        if key not in seen and bay.contains_block(_blk(blocks_data, bid, *key)):
            out.insert(0, key)
    return out


def _build_candidates(blocks_data, bays, assignments, window, cands_per_bay):
    cand = {b: {} for b in window}
    for b in window:
        for j, bay in enumerate(bays):
            cand[b][j] = _candidate_list(
                blocks_data, b, bay, assignments[b], cands_per_bay
            )
        cur = assignments[b]["bay_id"]
        if not cand[b].get(cur):
            return None
        if not any(cand[b][j] for j in cand[b]):
            return None
    return cand


def _add_vars(model, blocks_data, cand, window, horizon):
    pick = {}
    ent = {}
    ex = {}
    for b in window:
        opts = []
        for j, opts_j in cand[b].items():
            for ci in range(len(opts_j)):
                v = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                pick[b, j, ci] = v
                opts.append(v)
        model.AddExactlyOne(opts)
        rel = blocks_data[b]["release_time"]
        proc = blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] == ent[b] + proc)
        model.Add(ex[b] <= blocks_data[b]["due_date"])
    return pick, ent, ex


def _add_pair(model, cmp, blocks_data, bay, cand, pick, ent, ex, b, c, j):
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for bi, (bx, by, bo) in enumerate(cand[b][j]):
        Bb = _blk(blocks_data, b, bx, by, bo)
        for ci, (cx, cy, co) in enumerate(cand[c][j]):
            flags = _geo_flags(bay, Bb, _blk(blocks_data, c, cx, cy, co))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, bi], pick[c, j, ci]], cond[key])


def _add_frozen(model, cmp, blocks_data, bay, cand, pick, ent, ex, b, j, frozen):
    for fb, real in frozen:
        ef = int(real["entry"])
        xf = int(real["exit"])
        Fb = _blk(
            blocks_data, fb, real["x"], real["y"], real["orient_idx"]
        )
        cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
        for ci, (x, y, oi) in enumerate(cand[b][j]):
            flags = _geo_flags(bay, _blk(blocks_data, b, x, y, oi), Fb)
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci]], cond[key])


def _add_geometry(model, cmp, blocks_data, bays, cand, pick, ent, ex,
                  assignments, window):
    win_set = set(window)
    for j, bay in enumerate(bays):
        active = [b for b in window if cand[b].get(j)]
        frozen = [
            (bid, a)
            for bid, a in assignments.items()
            if bid not in win_set and a["bay_id"] == j
        ]
        for b in active:
            _add_frozen(model, cmp, blocks_data, bay, cand, pick, ent, ex,
                        b, j, frozen)
        for ix, b in enumerate(active):
            for c in active[ix + 1:]:
                _add_pair(model, cmp, blocks_data, bay, cand, pick, ent, ex,
                          b, c, j)


def _add_objective(model, prob_info, blocks_data, bays, cand, pick, window,
                   assignments):
    w2 = int(prob_info["weights"]["w2"])
    w3 = int(prob_info["weights"]["w3"])
    fixed_load = [0 for _ in bays]
    win_set = set(window)
    for bid, a in assignments.items():
        if bid not in win_set:
            fixed_load[a["bay_id"]] += int(blocks_data[bid]["workload"])

    max_load = int(sum(b["workload"] for b in blocks_data)) + 1
    loads = []
    for j in range(len(bays)):
        load = model.NewIntVar(0, max_load, f"load_{j}")
        terms = [fixed_load[j]]
        for b in window:
            for ci in range(len(cand[b].get(j, []))):
                terms.append(int(blocks_data[b]["workload"]) * pick[b, j, ci])
        model.Add(load == sum(terms))
        loads.append(load)

    bay_w = [d.get("weight", 1.0) for d in prob_info["bays"]]
    z2_scaled = model.NewIntVar(0, max_load * 1000, "z2s")
    for j1 in range(len(bays)):
        for j2 in range(len(bays)):
            if j1 != j2:
                model.Add(
                    z2_scaled >= int(bay_w[j1] * 100) * loads[j1]
                    - int(bay_w[j2] * 100) * loads[j2]
                )
    z2 = model.NewIntVar(0, max_load * 10, "z2")
    model.AddDivisionEquality(z2, z2_scaled, 100)

    z3_terms = []
    for b in window:
        prefs = blocks_data[b]["bay_preferences"]
        smax = max(prefs)
        for j in range(len(bays)):
            for ci in range(len(cand[b].get(j, []))):
                z3_terms.append((smax - prefs[j]) * pick[b, j, ci])
    model.Minimize(w2 * z2 + w3 * sum(z3_terms))


def _extract(solver, pick, cand, ent, ex, window, assignments):
    out = {bid: dict(a) for bid, a in assignments.items()}
    for b in window:
        for j, opts in cand[b].items():
            for ci, (x, y, oi) in enumerate(opts):
                if solver.Value(pick[b, j, ci]):
                    out[b] = {
                        "block_id": b,
                        "bay_id": j,
                        "x": x,
                        "y": y,
                        "orient_idx": oi,
                        "entry": solver.Value(ent[b]),
                        "exit": solver.Value(ex[b]),
                    }
                    break
    return out


def _solve_window(prob_info, assignments, window, deadline, cands_per_bay,
                  cpsat_t):
    blocks_data = prob_info["blocks"]
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    cand = _build_candidates(blocks_data, bays, assignments, window, cands_per_bay)
    if cand is None:
        return None

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    horizon = max(max(a["exit"] for a in assignments.values()),
                  max(b["due_date"] for b in blocks_data))
    pick, ent, ex = _add_vars(model, blocks_data, cand, window, horizon)
    _add_geometry(model, cmp, blocks_data, bays, cand, pick, ent, ex,
                  assignments, window)
    _add_objective(model, prob_info, blocks_data, bays, cand, pick, window,
                   assignments)
    for b in window:
        real = assignments[b]
        model.AddHint(ent[b], int(real["entry"]))
        model.AddHint(ex[b], int(real["exit"]))
        for ci, opt in enumerate(cand[b][real["bay_id"]]):
            if opt == (int(real["x"]), int(real["y"]), int(real["orient_idx"])):
                model.AddHint(pick[b, real["bay_id"], ci], 1)
            else:
                model.AddHint(pick[b, real["bay_id"], ci], 0)

    remain = deadline - time.monotonic() - 1.0
    if remain < 1.0:
        return None
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(cpsat_t, remain)
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return _extract(solver, pick, cand, ent, ex, window, assignments)


def solve(prob_info, assignments, deadline, max_blocks=260, top=12,
          blockers_per=3, cands_per_bay=5, cpsat_t=8.0):
    """Return an improved assignments dict or None.

    The function does not call check_feasibility. The caller must full-check and
    keep only strict improvements with Z1 still zero.
    """
    if not _HAVE_ORTOOLS:
        return None
    blocks_data = prob_info["blocks"]
    if len(blocks_data) > max_blocks or deadline - time.monotonic() < 3.0:
        return None

    best = assignments
    for focus in _offenders(blocks_data, best, top):
        if deadline - time.monotonic() < 2.0:
            break
        cur_bay = best[focus]["bay_id"]
        for target in _target_bays(blocks_data[focus], cur_bay):
            blockers = _blockers_for_target(
                blocks_data, best, target, focus, blockers_per
            )
            if not blockers:
                continue
            window = [focus] + blockers
            cand = _solve_window(
                prob_info, best, window, deadline, cands_per_bay, cpsat_t
            )
            if cand is not None:
                return cand
    return None
