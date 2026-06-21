"""Per-bay tardiness lower-bound probe.

Decisive experiment before building a per-bay scheduling MIP into the shipped
solver: does the reinsertion engine already sit near the per-bay optimum, or is
there headroom a MIP could capture?

For each instance we (1) run the real engine, (2) read its per-bay block sets and
achieved per-bay tardiness, then (3) for each bay solve the geometry-free relaxed
problem to a valid LOWER bound on that bay's tardiness:

    minimize  w1 * Sigma_i max(0, entry_i + proc_i - due_i)
    s.t.      entry_i >= release_i,            entry_i integer
              Sigma_{i present at u} area_i <= bay_area    for every integer u

This drops 2D geometry + crane to a 1D cumulative-area resource, so its optimum is
a valid lower bound on the true per-bay tardiness (looser feasibility => lower or
equal optimum). Entry times are integers in the grader, so the integer-time model
IS the relaxation exactly; Gurobi's dual bound (ObjBound) is a valid LB even when
the solve times out. Compare LB to engine-achieved:

  LB ~= achieved  -> engine already near per-bay optimum; a MIP cannot help. STOP.
  LB << achieved  -> relaxation headroom exists; worth building the MIP + realizer.

Env: INSTS (default 6,13,18), DIR (default instances2), BUDGET engine secs (30),
     MIP_T per-bay MIP secs (15), VARCAP skip bays whose model exceeds it (2400).
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from contextlib import redirect_stdout
from io import StringIO

from shapely.geometry import Polygon

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import myalgorithm  # noqa: E402
import utils  # noqa: E402

INSTS = [s.strip() for s in os.environ.get("INSTS", "6,13,18").split(",") if s.strip()]
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BUDGET = float(os.environ.get("BUDGET", "30"))
MIP_T = float(os.environ.get("MIP_T", "15"))
VARCAP = int(os.environ.get("VARCAP", "2400"))


def _area(blk: dict) -> float:
    """Footprint area from orientation-0 polygon (rotations preserve area)."""
    layer = blk["shape"][0]["layers"][0]
    return Polygon(layer).area


def _area_greedy(blocks_data, idxs, bay_area):
    """Tardiness of an EDD list-schedule that respects ONLY 1D cumulative area
    capacity -- no 2D geometry, no crane. Scales to any bay size (no MIP/license).

    Each block enters at the earliest integer time >= release such that adding its
    area keeps the bay's cumulative area <= capacity for its whole stay [t, t+p).
    This is a heuristic upper bound on the area-relaxation optimum, so it diagnoses
    the binding constraint: if this is ~0 where the engine is large, the bottleneck
    is geometry/crane (which a scheduling MIP cannot model), not area contention.
    """
    r = {i: blocks_data[i]["release_time"] for i in idxs}
    p = {i: blocks_data[i]["processing_time"] for i in idxs}
    d = {i: blocks_data[i]["due_date"] for i in idxs}
    a = {i: _area(blocks_data[i]) for i in idxs}
    order = sorted(idxs, key=lambda i: (d[i], r[i]))
    placed = []  # (start, end, area)

    def load_at(u):
        return sum(ar for s, e, ar in placed if s <= u < e)

    tard = 0.0
    for i in order:
        t = r[i]
        while True:
            # candidate window [t, t+p); peak load at t and at every interval start
            # inside the window (load only rises at starts).
            pts = [t] + [s for s, e, _ in placed if t < s < t + p[i]]
            if all(load_at(u) + a[i] <= bay_area + 1e-9 for u in pts):
                break
            # jump to the next time a block leaves (load can only drop at ends).
            ends = [e for s, e, _ in placed if e > t]
            t = min(ends) if ends else t + 1
        placed.append((t, t + p[i], a[i]))
        tard += max(0.0, t + p[i] - d[i])
    return tard


def _perbay_lb(blocks_data, idxs, bay_area, w1, mip_t, makespan):
    """Lower bound on tardiness for the blocks `idxs` sharing one bay.

    `makespan` is the engine's achieved max exit time in this bay. Left-shifting
    any schedule never raises tardiness, so a relaxation optimum exists within this
    makespan -- entry windows [r_i, makespan - p_i] do not exclude it. If the model
    still exceeds VARCAP we coarsen the entry grid by an integer step; a coarsened
    model is a RESTRICTION, so its best feasible solution (ObjVal) is >= the true
    relaxation optimum, which means ObjVal < achieved still proves real headroom.

    Returns (lb, relaxed_obj, nvars, status). lb = dual bound (strict LB, valid only
    when step==1). relaxed_obj = best feasible relaxed-schedule tardiness found.
    """
    import gurobipy as gp
    from gurobipy import GRB

    r = {i: blocks_data[i]["release_time"] for i in idxs}
    p = {i: blocks_data[i]["processing_time"] for i in idxs}
    d = {i: blocks_data[i]["due_date"] for i in idxs}
    a = {i: _area(blocks_data[i]) for i in idxs}

    t0 = min(r[i] for i in idxs)
    hi = int(makespan)
    raw = sum(max(0, hi - p[i] - r[i] + 1) for i in idxs)
    step = max(1, -(-raw // VARCAP))  # ceil(raw / VARCAP); 1 => exact integer grid
    windows = {i: list(range(r[i], hi - p[i] + 1, step)) or [r[i]] for i in idxs}
    nvars = sum(len(w) for w in windows.values())

    env = gp.Env(empty=True)
    env.setParam("OutputFlag", 0)
    env.start()
    m = gp.Model(env=env)
    m.setParam("TimeLimit", mip_t)

    x = {(i, t): m.addVar(vtype=GRB.BINARY) for i in idxs for t in windows[i]}
    for i in idxs:
        m.addConstr(gp.quicksum(x[i, t] for t in windows[i]) == 1)
    for u in range(t0, hi + 1, step):
        terms = [a[i] * x[i, t] for i in idxs for t in windows[i] if t <= u < t + p[i]]
        if terms:
            m.addConstr(gp.quicksum(terms) <= bay_area)
    obj = gp.quicksum(max(0, t + p[i] - d[i]) * x[i, t] for i in idxs for t in windows[i])
    m.setObjective(obj, GRB.MINIMIZE)
    try:
        m.optimize()
    except gp.GurobiError as e:
        if "too large" in str(e).lower():
            return None, None, nvars, f"too_big(step={step})"
        raise

    lb = (m.ObjBound * w1) if step == 1 else None
    relaxed = (m.ObjVal * w1) if m.SolCount > 0 else None
    return lb, relaxed, nvars, f"step={step} gap={m.MIPGap:.3f}"


def main():
    print(f"=== per-bay LB probe: budget={BUDGET:.0f}s mip_t={MIP_T:.0f}s varcap={VARCAP} ===")
    for name in INSTS:
        prob = json.load(open(os.path.join(DIR, f"prob_{name}.json")))
        bd = prob["blocks"]
        w1 = prob["weights"]["w1"]
        bays = prob["bays"]
        with redirect_stdout(StringIO()):
            sol = myalgorithm.algorithm(prob, BUDGET)
            r = utils.check_feasibility(prob, sol)
        if not r["feasible"]:
            print(f"\nprob_{name}: ENGINE INFEASIBLE -- skipping")
            continue
        assigns, _, _, _ = myalgorithm._parse_solution(prob, sol)
        bay_blocks = defaultdict(list)
        ach = defaultdict(float)
        makespan = defaultdict(float)
        for bid, a in assigns.items():
            j = a["bay_id"]
            bay_blocks[j].append(bid)
            ach[j] += max(0.0, a["exit"] - bd[bid]["due_date"])
            makespan[j] = max(makespan[j], a["exit"])
        print(f"\nprob_{name} (b{len(bd)}/{len(bays)})  engine Z1={r['obj1']:.0f}  w1={w1}")
        tot_ach = tot_ag = 0.0
        for j in sorted(bay_blocks):
            idxs = bay_blocks[j]
            bay_area = bays[j]["width"] * bays[j]["height"]
            ach_j = ach[j] * w1
            ag_j = _area_greedy(bd, idxs, bay_area) * w1
            tot_ach += ach_j
            tot_ag += ag_j
            head = (ach_j - ag_j) / ach_j * 100 if ach_j > 0 else 0.0
            print(f"  bay{j}: nblk={len(idxs):3d} achieved={ach_j:13.0f}  "
                  f"area-only(EDD)={ag_j:13.0f}  area-headroom={head:5.1f}%")
        if tot_ach > 0:
            print(f"  TOTAL achieved={tot_ach:.0f}  area-only={tot_ag:.0f}  "
                  f"area-headroom={(tot_ach-tot_ag)/tot_ach*100:.1f}%")
    print("\n=== DONE ===")


if __name__ == "__main__":
    main()
