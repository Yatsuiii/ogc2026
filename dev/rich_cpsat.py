"""Rich-candidate whole-instance CP-SAT: joint (bay, position, timing) solve over
candidate placements harvested from MULTIPLE solutions, not anchored to one incumbent.

Why: full_cpsat's _candidates only encode positions around a single incumbent, so a
different bay partition is unrepresentable (debunked as a P2 weapon 07-11). Here the
candidate set spans partitions (e.g. pipeline incumbent UNION floor-partition
realization), and entry/exit are free ints, so the solver can mix partitions and
re-time everything jointly -- the move realize-then-settle provably cannot make.

Objective is CHECKER-EXACT, unlike the shipped full_cpsat whose Z2 uses a
nonexistent bay "weight" key: u_j = avg_bay_area/area_j, float workloads scaled 1e4,
Z2 = floor(max pairwise weighted-load diff) via AddDivisionEquality. Weights are
integers in every OGC instance, so the model objective equals the checker objective
exactly and an incumbent upper bound can be imposed without excluding the incumbent.
"""
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v63")

import baseline_greedy as bg  # noqa: E402
from cpsat_repair import _Cmp, _blk  # noqa: E402
import full_cpsat as fc  # noqa: E402
from utils import Bay  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

SC = 10 ** 4


def merge_candidates(blocks_data, bays, sources):
    """cand[b][j] = [(x, y, orient), ...], the union of each block's placements
    across solution dicts (assignments keyed by block id). Placements are validated
    against the bay so a corrupt source cannot poison the model."""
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


def _grid_positions(block, bay, cap, pitch=1):
    """Grid for one block in one bay: per fitting orientation, x/y at multiples of
    the block's own bbox dims (pitch=1, coarse) or fractions thereof (pitch=2 =
    half-pitch, denser) plus the far edges. Pitch trades candidate-space richness
    against the quadratic pairwise geometry precompute."""
    out = []
    for oi in range(len(block["shape"])):
        x0, y0, x1, y1 = bg._block_bbox(block, oi)
        w, h = int(x1 - x0), int(y1 - y0)
        if w > bay.width + 1e-6 or h > bay.height + 1e-6:
            continue
        xs = sorted(set(list(range(0, int(bay.width) - w + 1, max(1, w // pitch)))
                        + [int(bay.width) - w]))
        ys = sorted(set(list(range(0, int(bay.height) - h + 1, max(1, h // pitch)))
                        + [int(bay.height) - h]))
        out.extend((x, y, oi) for x in xs for y in ys)
        if len(out) >= 4 * cap:
            break
    return out


def enrich_targeted(blocks_data, bays, cand, target_bay, hint, cap=16):
    """Give every block whose hint bay differs from `target_bay[b]` a grid of
    positions in its target bay (validated, deduped, capped). This is the focused
    richness: only the partition-disagreement blocks grow the model."""
    moved = 0
    for b, a in hint.items():
        j = target_bay[b]
        if a["bay_id"] == j:
            continue
        moved += 1
        have = set(cand[b][j])
        added = 0
        for key in _grid_positions(blocks_data[b], bays[j], cap):
            if added >= cap:
                break
            if key in have:
                continue
            if bays[j].contains_block(_blk(blocks_data, b, *key)):
                have.add(key)
                cand[b][j].append(key)
                added += 1
    return moved


def _add_grid(blocks_data, b, bay, lst, cap, pitch):
    """Append up to `cap` validated grid positions for block b in `bay` to `lst`."""
    have = set(lst)
    added = 0
    for key in _grid_positions(blocks_data[b], bay, cap, pitch):
        if added >= cap:
            break
        if key not in have and bay.contains_block(_blk(blocks_data, b, *key)):
            have.add(key)
            lst.append(key)
            added += 1


def enrich_all(blocks_data, bays, cand, cap=12, pitch=1):
    """Grid for EVERY (block, bay): full repack freedom, so incumbents can
    rearrange to make room for partition moves. Tractable only with a tardiness
    budget pruning the pairwise build (see _add_gates_pruned)."""
    for b in range(len(blocks_data)):
        for j, bay in enumerate(bays):
            _add_grid(blocks_data, b, bay, cand[b][j], cap, pitch)


def enrich_window(blocks_data, bays, cand, hint, s_budget, cap=10, pitch=1,
                  target_bay=None, floor_cap=4):
    """Grid enrichment restricted to the tardy neighborhoods. Tardy blocks get grid
    freedom in EVERY bay (clearing one may require emigrating); non-tardy blocks
    whose presence window [rel, max(due, rel+proc)+S] overlaps a tardy window get
    grid freedom only in their CURRENT bay (they shuffle to unblock a path, they
    don't emigrate -- cross-bay diversity for them still comes from the solution
    sources). This asymmetry is what keeps the pairwise build tractable at
    200-300 blocks: same-bay candidate combos drop ~10x vs all-bay freedom.
    Returns (n_tardy, n_rich)."""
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
                _add_grid(blocks_data, b, bay, cand[b][j], cap, pitch)
        else:
            j = hint[b]["bay_id"]
            _add_grid(blocks_data, b, bays[j], cand[b][j], cap, pitch)
            # Partition-directed emigration: a few positions in the block's
            # floor-target bay stand in for the (expensive) floor-realized
            # source -- the floor MIP tells the block WHERE to go, the grid
            # supplies candidate positions there.
            if target_bay is not None and target_bay[b] != j:
                _add_grid(blocks_data, b, bays[target_bay[b]],
                          cand[b][target_bay[b]], floor_cap, pitch)
    return len(tardy), len(rich)


def enrich_floor(blocks_data, bays, cand, target_bay, cap=40, pitch=3):
    """Force the floor partition: drop every non-target-bay candidate (so exactly-one
    picks the target bay) and pack a dense self-pitch grid into the target bay. A
    block whose target bay cannot even geometrically hold it is left with an empty
    candidate list -- the caller counts these as hard partition infeasibilities."""
    for b in range(len(blocks_data)):
        j = target_bay[b]
        for k in range(len(bays)):
            if k != j:
                cand[b][k] = []
        have = set(cand[b][j])
        for key in _grid_positions(blocks_data[b], bays[j], cap, pitch):
            if len(have) >= cap:
                break
            if key not in have and bays[j].contains_block(_blk(blocks_data, b, *key)):
                have.add(key)
                cand[b][j].append(key)


def _add_gates_pruned(model, cmp, blocks_data, bays, cand, pick, ent, ex, n, nb,
                      build_deadline, s_budget, z1_zero=False):
    """Same-bay pairwise geometry gates with temporal-window pruning: block b's
    presence lies within [rel_b, hi_b], so pairs with disjoint windows can never
    interact and need no gates. hi_b is due_b when Z1=0 is enforced (the tightest
    bound, since every exit <= due), else max(due_b, rel_b+proc_b) + tardiness
    budget S. This pruning is what makes the all-blocks grid model buildable at
    shapely speed, and the Z1=0 window is dramatically tighter."""
    from cpsat_repair import _pair_conds
    lo = [int(b["release_time"]) for b in blocks_data]
    if z1_zero:
        hi = [int(b["due_date"]) for b in blocks_data]
    else:
        hi = [max(int(b["due_date"]), lo[i] + int(b["processing_time"]))
              + (s_budget if s_budget is not None else 10 ** 9)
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


def _add_exact_objective(model, prob_info, blocks_data, cand, pick, ent, ex,
                         n, nb, horizon, ub=None, z1_zero=False):
    """Checker-exact w1*Z1 + w2*Z2 + w3*Z3. When z1_zero, every exit is hard-bounded
    on-time upstream so the tardiness term is identically 0 and dropped -- the
    objective collapses to the pure w2*Z2+w3*Z3 partition problem, far better
    conditioned for CP-SAT than the w1-dominated mixed model."""
    w = prob_info["weights"]
    w1, w2, w3 = int(w["w1"]), int(w["w2"]), int(w["w3"])
    tard = []
    if not z1_zero:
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
    obj = w2 * z2 + w3 * z3
    if not z1_zero:
        obj = w1 * sum(tard) + obj
    if ub is not None:
        model.Add(obj <= int(ub))
    model.Minimize(obj)


def _add_hint(model, cand, pick, ent, ex, hint):
    for b, a in hint.items():
        j = a["bay_id"]
        key = (int(a["x"]), int(a["y"]), a["orient_idx"])
        for ci, c in enumerate(cand[b][j]):
            if c == key:
                model.AddHint(pick[b, j, ci], 1)
                break
        model.AddHint(ent[b], int(a["entry"]))
        model.AddHint(ex[b], int(a["exit"]))


def solve_rich(prob_info, cand, hint, cpsat_t=300.0, build_t=600.0, workers=8,
               ub=None, tard_budget=None, z1_zero=False, log=False):
    """Returns (assignments-or-None, status-string, bound). `hint` must be one of the
    candidate sources so the incumbent stays representable; `ub` (checker objective of
    the hint) prunes without excluding it. `tard_budget` (typically ub // w1, implied
    by ub) bounds every exit to max(due, rel+proc) + S and prunes the gate build.

    `z1_zero` hard-constrains every block on-time (exit <= due). SOUND only when a
    Z1=0 solution is in the candidate set (the caller's incumbent hint is one), which
    keeps the model feasible while deleting the whole tardiness dimension: the
    dominant w1 term vanishes, entry/exit domains collapse to [rel, due], and the
    pairwise gate build prunes on the tight due-windows. This is the P2 lever -- the
    board-P2 class is Z1=0, so constraining it focuses all search on the Z2/Z3
    partition CP-SAT was drowning under the w1-scaled mixed objective."""
    blocks_data = prob_info["blocks"]
    n = len(blocks_data)
    bays = [Bay.from_dict(d, j) for j, d in enumerate(prob_info["bays"])]
    nb = len(bays)

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    horizon = (max(max(int(a["exit"]) for a in hint.values()),
                   max(int(b["due_date"]) for b in blocks_data))
               + 2 * max(int(b["processing_time"]) for b in blocks_data))
    pick, ent, ex = fc._add_vars(model, blocks_data, cand, n, nb, horizon)
    if z1_zero:
        for b in range(n):
            model.Add(ex[b] <= int(blocks_data[b]["due_date"]))
    elif tard_budget is not None:
        for b in range(n):
            rel = int(blocks_data[b]["release_time"])
            proc = int(blocks_data[b]["processing_time"])
            due = int(blocks_data[b]["due_date"])
            model.Add(ex[b] <= max(due, rel + proc) + tard_budget)
    if not _add_gates_pruned(model, cmp, blocks_data, bays, cand, pick, ent, ex,
                             n, nb, time.monotonic() + build_t, tard_budget,
                             z1_zero=z1_zero):
        return None, "build-timeout", None
    _add_exact_objective(model, prob_info, blocks_data, cand, pick, ent, ex,
                         n, nb, horizon, ub=ub, z1_zero=z1_zero)
    _add_hint(model, cand, pick, ent, ex, hint)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = workers
    if log:
        solver.parameters.log_search_progress = True
    status = solver.Solve(model)
    tag = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "feasible",
           cp_model.INFEASIBLE: "INFEASIBLE"}.get(status, "none")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, tag, None
    return (fc._extract(solver, pick, cand, n, nb, ent, ex), tag,
            solver.BestObjectiveBound())
