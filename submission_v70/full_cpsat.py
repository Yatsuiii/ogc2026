"""Whole-instance exact CP-SAT construction for SMALL instances.

Why this exists: on Z1=0/small instances the objective is a pure w2*Z2+w3*Z3 bay
partition problem, and repeated reach attempts (2026-07-10: rebuild-to-target,
move-to-target, swap-to-target, all against a geometry-free MIP bound) show the
heuristic pipeline's PACKED geometry blocks it from reaching the assignment optimum,
even though the MIP target itself is often 3-17x lower. cpsat_repair.py already
proves the exact pairwise-geometry + Stage-5 encoding is correct and grader-feasible
for one bay's window; this generalizes it to the WHOLE instance across ALL bays at
once, so blocks pick their bay jointly with position/orientation/timing under the
real objective (not the relaxed assignment-only floor). No local instance is small
enough to validate this against (all 40 dev instances are >=100 blocks) -- this is a
blind, size-gated bet for however small the hidden P1/P2/P3 turn out to be.

Model: each block picks one (bay, x, y, orient) candidate (own current placement
always included) plus entry/exit int vars. Pairwise geometry gates apply ONLY to
same-bay candidate pairs (cross-bay pairs never interact -- see cpsat_repair.py's
_pair_conds for the Stage-5-exact per-pair logic, reused verbatim). Objective is the
TRUE w1*tardiness + w2*Z2 + w3*Z3 (Z2 continuous, matching the tiebreak MIP; the
checker's floor makes this an upper bound within < w2, immaterial at this scale).

Contract: solve() returns a full assignments dict or None (ortools absent, instance
too large, or no feasible/improving solution found in budget). The caller must run it
through the standard full check_feasibility + keep-best gate -- this module makes no
feasibility claim of its own beyond "CP-SAT thinks it satisfies the encoded
constraints", and Stage-5's real replay is the only ground truth.
"""
from __future__ import annotations

import time

from cpsat_repair import _Cmp, _add_frozen  # noqa: F401 (frozen unused here, kept for parity)
from cpsat_repair import _blk, _candidates, _geo_flags, _pair_conds, _KEYS, _HAVE_ORTOOLS
from utils import Bay

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model


def _gate(model, lits, active):
    model.AddBoolOr([x.Not() for x in lits] + [a.Not() for a in active])


def _build_candidates(blocks_data, bays, assignments, n, nb, cands_per_bay):
    """Candidates per (block, bay); None if any block has nowhere to go."""
    cand = {b: {} for b in range(n)}
    for b in range(n):
        for j in range(nb):
            opts = _candidates(blocks_data, b, bays[j], [], assignments[b], cands_per_bay)
            cand[b][j] = [c for c in opts
                         if bays[j].contains_block(_blk(blocks_data, b, *c))][:cands_per_bay]
        if not any(cand[b][j] for j in range(nb)):
            return None  # block has nowhere to go in any bay -- bail, let heuristic own it
    return cand


def _add_vars(model, blocks_data, cand, n, nb, horizon):
    pick, ent, ex = {}, {}, {}
    for b in range(n):
        opts = []
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                v = model.NewBoolVar(f"p_{b}_{j}_{ci}")
                pick[b, j, ci] = v
                opts.append(v)
        model.AddExactlyOne(opts)
        rel, proc = blocks_data[b]["release_time"], blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    return pick, ent, ex


def _add_geometry_gates(model, cmp, blocks_data, bays, cand, pick, ent, ex, n, nb,
                        build_deadline):
    """Same-bay pairwise geometry gates; cross-bay candidate pairs never interact.
    Returns False (abort the whole solve) if the pairwise precompute -- the expensive
    part, O((n*cands)^2) shapely/C checks per bay -- would overrun build_deadline: a
    partially-gated model is UNSOUND (missing gates admit colliding placements), so
    there is no salvaging a timeout mid-build."""
    for j in range(nb):
        for b in range(n):
            if not cand[b][j]:
                continue
            if time.monotonic() >= build_deadline:
                return False
            for c in range(b + 1, n):
                if not cand[c][j]:
                    continue
                cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
                _add_pair(model, blocks_data, bays[j], cand, pick, cond, b, c, j)
    return True


def _add_pair(model, blocks_data, bay, cand, pick, cond, b, c, j):
    for ci, (x1, y1, o1) in enumerate(cand[b][j]):
        Xb = _blk(blocks_data, b, x1, y1, o1)
        for ck, (x2, y2, o2) in enumerate(cand[c][j]):
            flags = _geo_flags(bay, Xb, _blk(blocks_data, c, x2, y2, o2))
            for flag, key in zip(flags, _KEYS):
                if flag:
                    _gate(model, [pick[b, j, ci], pick[c, j, ck]], cond[key])


def _add_objective(model, prob_info, blocks_data, cand, pick, ent, ex, n, nb, horizon):
    w1, w2, w3 = prob_info["weights"]["w1"], prob_info["weights"]["w2"], prob_info["weights"]["w3"]
    tard = []
    for b in range(n):
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - blocks_data[b]["due_date"], 0])
        tard.append(t)

    wl = [blocks_data[b]["workload"] for b in range(n)]
    bay_w = [d.get("weight", 1.0) for d in prob_info["bays"]]
    max_load = int(sum(wl)) + 1
    load = []
    for j in range(nb):
        lv = model.NewIntVar(0, max_load, f"load_{j}")
        model.Add(lv == sum(int(wl[b]) * pick[b, j, ci]
                            for b in range(n) for ci in range(len(cand[b][j]))))
        load.append(lv)
    z2_scaled = model.NewIntVar(0, max_load * 1000, "z2s")  # scaled by 100 (bay_w precision)
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                model.Add(z2_scaled >= int(bay_w[j1] * 100) * load[j1] - int(bay_w[j2] * 100) * load[j2])
    z2 = model.NewIntVar(0, max_load * 10, "z2")
    model.AddDivisionEquality(z2, z2_scaled, 100)

    pref = [blocks_data[b]["bay_preferences"] for b in range(n)]
    smax = [max(p) for p in pref]
    z3_terms = [pick[b, j, ci] * (smax[b] - pref[b][j])
               for b in range(n) for j in range(nb) for ci in range(len(cand[b][j]))]

    model.Minimize(int(w1) * sum(tard) + int(w2) * z2
                   + int(w3) * sum(z3_terms))


def _extract(solver, pick, cand, n, nb, ent, ex):
    out = {}
    for b in range(n):
        for j in range(nb):
            for ci in range(len(cand[b][j])):
                if solver.Value(pick[b, j, ci]):
                    x, y, oi = cand[b][j][ci]
                    out[b] = {"block_id": b, "bay_id": j, "x": x, "y": y,
                             "orient_idx": oi, "entry": solver.Value(ent[b]),
                             "exit": solver.Value(ex[b])}
    return out


def solve(prob_info, assignments, deadline, max_blocks=120, cands_per_bay=5,
         cpsat_t=60.0):
    """Full joint solve: every block picks (bay, x, y, orient, entry, exit) at once
    under the true objective. Returns a new assignments dict or None (ortools absent,
    instance too large, model build would overrun, no candidates for some block, or
    no feasible solve in budget). The pairwise-geometry build gets at most 60% of the
    remaining time so a slow build cannot eat the solver's slice, and aborts hard at
    its deadline (deadline - 2s safety margin) -- a partially-built model is unsound."""
    if not _HAVE_ORTOOLS:
        return None
    blocks_data = prob_info["blocks"]
    n = len(blocks_data)
    if n > max_blocks or n == 0:
        return None
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    nb = len(bays)

    cand = _build_candidates(blocks_data, bays, assignments, n, nb, cands_per_bay)
    if cand is None:
        return None

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    horizon = max(a["exit"] for a in assignments.values()) + 1
    pick, ent, ex = _add_vars(model, blocks_data, cand, n, nb, horizon)
    build_deadline = min(deadline - 2.0,
                         time.monotonic() + 0.6 * (deadline - time.monotonic()))
    if not _add_geometry_gates(model, cmp, blocks_data, bays, cand, pick, ent, ex,
                               n, nb, build_deadline):
        return None
    _add_objective(model, prob_info, blocks_data, cand, pick, ent, ex, n, nb, horizon)

    remaining = deadline - time.monotonic() - 2.0
    if remaining < 1.0:
        return None
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = min(cpsat_t, remaining)
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return _extract(solver, pick, cand, n, nb, ent, ex)
