"""Exact tardy-clearing: joint CP-SAT over the incumbent's tardy neighborhoods.

Why this exists (2026-07-11): on small-tardiness incumbents (a handful of tardy
blocks x a large w1), whether the pipeline clears the LAST few tardy blocks is
trajectory roulette -- prob_9/14/20/22/29's notorious +-15..50% run-to-run swings
are exactly this coin flip, and the deterministic grader freezes hidden cells
wherever one trajectory landed. This phase removes the coin flip: an exact joint
solve over (bay, position, entry, exit) restricted to the tardy blocks' time
neighborhoods. Validated locally: prob_14 236,186 (Z1=5) -> 139,306 (Z1=0), -41%,
organizer-checker-feasible, OPTIMAL in 83s; prob_29 full clear -5.6%; prob_22
partial clear -3.7%; exact no-op when Z1=0.

Candidate sources matter (prob_14 ablation): incumbent-only reaches -7.5%; adding
grid positions aimed at each block's floor-partition bay reaches -17%; adding the
floor-REALIZED construction (whose positions are mutually compatible as a set, so
many blocks can emigrate together) reaches -41%. The caller builds that source
with _assignment_start (0.1s with the C slot search) and passes it in `sources`.

Scaling keys (without which the model build explodes at 200-300 blocks):
  * tardy blocks get grid freedom in EVERY bay; non-tardy blocks whose presence
    window overlaps a tardy window get grid freedom in their CURRENT bay plus a
    few positions in their floor-target bay -- ~10x pair-combo cut vs all-bay;
  * every exit is bounded by max(due, rel+proc) + S with S = Z1(incumbent) + slack,
    sound for every Z1-non-increasing solution, and pairs with disjoint windows
    need no geometry gates at all.

Contract: clear() returns a full assignments dict or None (no tardiness, ortools
absent, build overran its slice, or no solve). The caller adopts only through the
standard full check_feasibility + strict-improvement gate. The in-process checker
is the compiled fast geometry (over-rejecting = stricter than the grader), so an
accepted solution is always grader-feasible.
"""
from __future__ import annotations

import time

import baseline_greedy as bg
from cpsat_repair import _Cmp, _blk, _pair_conds, _HAVE_ORTOOLS
import full_cpsat as fc
from utils import Bay

if _HAVE_ORTOOLS:
    from ortools.sat.python import cp_model

SC = 10 ** 4


def floor_bay_of(prob_info, t_limit=8.0):
    """Checker-exact partition floor (min w2*Z2 + w3*Z3 over bay assignments, no
    geometry): u_j = avg_bay_area/area_j, float workloads scaled 1e4, floored Z2.
    Returns {block_id: bay_j} or None."""
    if not _HAVE_ORTOOLS:
        return None
    bd = prob_info["blocks"]
    nb = len(prob_info["bays"])
    w2, w3 = int(prob_info["weights"]["w2"]), int(prob_info["weights"]["w3"])
    areas = [d["width"] * d["height"] for d in prob_info["bays"]]
    avg = sum(areas) / nb
    u = [avg / a for a in areas]
    m = cp_model.CpModel()
    pick = {(b, j): m.NewBoolVar("") for b in range(len(bd)) for j in range(nb)}
    for b in range(len(bd)):
        m.AddExactlyOne(pick[b, j] for j in range(nb))
    maxw = sum(x["workload"] for x in bd)
    load = []
    for j in range(nb):
        lv = m.NewIntVar(0, int(u[j] * maxw * SC) + 1, "")
        m.Add(lv == sum(round(u[j] * bd[b]["workload"] * SC) * pick[b, j]
                        for b in range(len(bd))))
        load.append(lv)
    z2s = m.NewIntVar(0, int(max(u) * maxw * SC) + 1, "")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                m.Add(z2s >= load[j1] - load[j2])
    z2 = m.NewIntVar(0, int(max(u) * maxw) + 1, "")
    m.AddDivisionEquality(z2, z2s, SC)
    z3 = sum(pick[b, j] * (max(bd[b]["bay_preferences"]) - bd[b]["bay_preferences"][j])
             for b in range(len(bd)) for j in range(nb))
    m.Minimize(w2 * z2 + w3 * z3)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = t_limit
    s.parameters.num_search_workers = 8
    if s.Solve(m) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return {b: next(j for j in range(nb) if s.Value(pick[b, j]))
            for b in range(len(bd))}


def _grid_positions(block, bay, cap):
    """Self-pitch grid: per fitting orientation, x/y at multiples of the block's
    own bbox dims plus the far edges."""
    out = []
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = bg._block_bbox(block, oi)
        w, h = int(x1 - x0), int(y1 - y0)
        if w > bay.width + 1e-6 or h > bay.height + 1e-6:
            continue
        xs = sorted(set(list(range(0, int(bay.width) - w + 1, max(1, w)))
                        + [int(bay.width) - w]))
        ys = sorted(set(list(range(0, int(bay.height) - h + 1, max(1, h)))
                        + [int(bay.height) - h]))
        out.extend((x, y, oi) for x in xs for y in ys)
        if len(out) >= 4 * cap:
            break
    return out


def _add_grid(blocks_data, b, bay, lst, cap):
    have = set(lst)
    added = 0
    for key in _grid_positions(blocks_data[b], bay, cap):
        if added >= cap:
            break
        if key not in have and bay.contains_block(_blk(blocks_data, b, *key)):
            have.add(key)
            lst.append(key)
            added += 1


def _merge_sources(blocks_data, bays, sources):
    """cand[b][j] = validated union of each block's placements across sources."""
    n, nb = len(blocks_data), len(bays)
    cand = {b: {j: [] for j in range(nb)} for b in range(n)}
    seen = {b: set() for b in range(n)}
    for src in sources:
        for b, a in src.items():
            j = a["bay_id"]
            key = (int(a["x"]), int(a["y"]), a["orient_idx"])
            if (j,) + key in seen[b]:
                continue
            seen[b].add((j,) + key)
            if bays[j].contains_block(_blk(blocks_data, b, *key)):
                cand[b][j].append(key)
    return cand


def _enrich_window(blocks_data, bays, cand, hint, s_budget, cap, target_bay):
    """Tardy blocks roam all bays; window-overlapping neighbors shuffle in place
    plus a few positions in their floor-target bay (partition-directed emigration)."""
    n = len(blocks_data)
    lo = [int(b["release_time"]) for b in blocks_data]
    hi = [max(int(b["due_date"]), lo[i] + int(b["processing_time"])) + s_budget
          for i, b in enumerate(blocks_data)]
    tardy = [b for b, a in hint.items()
             if a["exit"] > blocks_data[b]["due_date"]]
    tset = set(tardy)
    rich = [b for b in range(n)
            if any(lo[b] < hi[t] and lo[t] < hi[b] for t in tardy)]
    for b in rich:
        if b in tset:
            for j, bay in enumerate(bays):
                _add_grid(blocks_data, b, bay, cand[b][j], cap)
            continue
        j = hint[b]["bay_id"]
        _add_grid(blocks_data, b, bays[j], cand[b][j], cap)
        if target_bay is not None and target_bay[b] != j:
            _add_grid(blocks_data, b, bays[target_bay[b]],
                      cand[b][target_bay[b]], max(2, cap // 2))
    return len(tardy)


def _add_gates_pruned(model, cmp, blocks_data, bays, cand, pick, ent, ex, n, nb,
                      build_deadline, s_budget):
    """Same-bay pairwise geometry gates, skipping pairs whose presence windows
    cannot overlap. Aborts (False) on build overrun -- a partially-gated model is
    unsound, so the caller must treat that as a no-op."""
    lo = [int(b["release_time"]) for b in blocks_data]
    hi = [max(int(b["due_date"]), lo[i] + int(b["processing_time"])) + s_budget
          for i, b in enumerate(blocks_data)]
    for j in range(nb):
        for b in range(n):
            if not cand[b][j]:
                continue
            if time.monotonic() >= build_deadline:
                return False
            for c in range(b + 1, n):
                if not cand[c][j] or lo[b] >= hi[c] or lo[c] >= hi[b]:
                    continue
                cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
                fc._add_pair(model, blocks_data, bays[j], cand, pick, cond, b, c, j)
    return True


def _add_objective(model, prob_info, blocks_data, cand, pick, ent, ex,
                   n, nb, horizon, ub):
    """Checker-exact w1*Z1 + w2*Z2 + w3*Z3 (u_j = avg_bay_area/area_j, float
    workloads scaled 1e4, floored Z2 -- NOT full_cpsat's nonexistent bay 'weight')."""
    w = prob_info["weights"]
    w1, w2, w3 = int(w["w1"]), int(w["w2"]), int(w["w3"])
    tard = []
    for b in range(n):
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - int(blocks_data[b]["due_date"]), 0])
        tard.append(t)
    areas = [d["width"] * d["height"] for d in prob_info["bays"]]
    avg = sum(areas) / nb
    u = [avg / a for a in areas]
    maxw = sum(x["workload"] for x in blocks_data)
    cap = int(max(u) * maxw * SC) + 1
    load = []
    for j in range(nb):
        lv = model.NewIntVar(0, cap, f"L{j}")
        model.Add(lv == sum(round(u[j] * blocks_data[b]["workload"] * SC) * pick[b, j, ci]
                            for b in range(n) for ci in range(len(cand[b][j]))))
        load.append(lv)
    z2s = model.NewIntVar(0, cap, "z2s")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                model.Add(z2s >= load[j1] - load[j2])
    z2 = model.NewIntVar(0, int(max(u) * maxw) + 1, "z2")
    model.AddDivisionEquality(z2, z2s, SC)
    pref = [b["bay_preferences"] for b in blocks_data]
    z3 = sum(pick[b, j, ci] * (max(pref[b]) - pref[b][j])
             for b in range(n) for j in range(nb) for ci in range(len(cand[b][j])))
    obj = w1 * sum(tard) + w2 * z2 + w3 * z3
    if ub is not None:
        model.Add(obj <= int(ub))
    model.Minimize(obj)


def _add_hint(model, cand, pick, ent, ex, hint):
    for b, a in hint.items():
        key = (int(a["x"]), int(a["y"]), a["orient_idx"])
        for ci, c in enumerate(cand[b][a["bay_id"]]):
            if c == key:
                model.AddHint(pick[b, a["bay_id"], ci], 1)
                break
        model.AddHint(ent[b], int(a["entry"]))
        model.AddHint(ex[b], int(a["exit"]))


def clear(prob_info, sources, deadline, ub=None, cap=8, s_extra=4, workers=8,
          target_bay=None):
    """Exact tardy-clearing solve. sources[0] is the incumbent (also the hint);
    later sources contribute alternative placements (e.g. the floor-realized
    construction). Returns a new assignments dict or None."""
    if not _HAVE_ORTOOLS or not sources:
        return None
    hint = sources[0]
    blocks_data = prob_info["blocks"]
    n = len(blocks_data)
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    nb = len(bays)
    z1 = sum(max(0, int(a["exit"]) - int(blocks_data[b]["due_date"]))
             for b, a in hint.items())
    if z1 <= 0:
        return None
    S = min(int(z1) + s_extra, 30)

    cand = _merge_sources(blocks_data, bays, sources)
    if _enrich_window(blocks_data, bays, cand, hint, S, cap, target_bay) == 0:
        return None

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    horizon = (max(max(int(a["exit"]) for a in hint.values()),
                   max(int(b["due_date"]) for b in blocks_data))
               + 2 * max(int(b["processing_time"]) for b in blocks_data))
    pick, ent, ex = fc._add_vars(model, blocks_data, cand, n, nb, horizon)
    for b in range(n):
        rel = int(blocks_data[b]["release_time"])
        proc = int(blocks_data[b]["processing_time"])
        due = int(blocks_data[b]["due_date"])
        model.Add(ex[b] <= max(due, rel + proc) + S)
    build_deadline = min(deadline - 2.0,
                         time.monotonic() + 0.45 * (deadline - time.monotonic()))
    if not _add_gates_pruned(model, cmp, blocks_data, bays, cand, pick, ent, ex,
                             n, nb, build_deadline, S):
        return None
    _add_objective(model, prob_info, blocks_data, cand, pick, ent, ex,
                   n, nb, horizon, ub)
    _add_hint(model, cand, pick, ent, ex, hint)

    remaining = deadline - time.monotonic() - 2.0
    if remaining < 3.0:
        return None
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = remaining
    solver.parameters.num_search_workers = workers
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return fc._extract(solver, pick, cand, n, nb, ent, ex)
