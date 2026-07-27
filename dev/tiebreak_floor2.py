"""Why did the tiebreak variant reject on every local Z1=0 instance? (07-10 protocol)

Unlike dev/tiebreak_floor.py (June 27: runs the pipeline at a short budget, then compares),
this compares the geometry-free MIP floor against TODAY's converged 300s full-40 incumbents,
so it separates two explanations with opposite consequences for board P2:
  (a) incumbents already AT the floor -> nothing to gain locally; the hidden-P2 gap
      (54,696 vs top-60's 31,368) would still be open since that incumbent is NOT at floor;
  (b) floor is LOWER than incumbents but the realization path (_assignment_start + settle)
      cannot reach it -> the rejections are a machinery gap, fixable, P2 upside stronger.

Z2 note: the checker floors Z2, the MIP's z2 is continuous, so the bound can undershoot the
true reachable floor by < w2 -- immaterial at these scales.

Run: python dev/tiebreak_floor2.py  (Gurobi Threads=1: cheap, safe next to other runs)
"""
import json
import os
import time

import gurobipy as gp
from gurobipy import GRB

HERE = os.path.dirname(os.path.abspath(__file__))

# instance -> today's 300s full-40 incumbent objective (Z1=0, so obj = w2*floor(Z2) + w3*Z3)
INCUMBENT = {1: 2884, 2: 3690, 5: 74472, 8: 11252, 11: 79702,
             12: 115899, 13: 137349, 15: 55576}


def mip_floor(prob):
    bd = prob["blocks"]
    n_bays = len(prob["bays"])
    w2, w3 = prob["weights"]["w2"], prob["weights"]["w3"]
    bw_raw = [b.get("weight", 1.0) for b in prob["bays"]]
    wl = [b["workload"] for b in bd]
    pref = [b["bay_preferences"] for b in bd]
    smax = [max(p) for p in pref]
    n = len(bd)

    env = gp.Env(empty=True)
    env.setParam("OutputFlag", 0)
    env.start()
    m = gp.Model(env=env)
    m.setParam("TimeLimit", 60)
    m.setParam("MIPGap", 0.001)
    m.setParam("Threads", 1)
    x = m.addVars(n, n_bays, vtype=GRB.BINARY)
    m.addConstrs(x.sum(i, "*") == 1 for i in range(n))
    load = [gp.quicksum(x[i, j] * wl[i] for i in range(n)) for j in range(n_bays)]
    z2 = m.addVar(lb=0.0)
    for j1 in range(n_bays):
        for j2 in range(n_bays):
            if j1 != j2:
                m.addConstr(z2 >= bw_raw[j1] * load[j1] - bw_raw[j2] * load[j2])
    z3 = gp.quicksum(x[i, j] * (smax[i] - pref[i][j])
                     for i in range(n) for j in range(n_bays))
    m.setObjective(w2 * z2 + w3 * z3, GRB.MINIMIZE)
    m.optimize()
    if m.SolCount == 0:
        return None
    return m.ObjVal, m.MIPGap


for inst, inc in sorted(INCUMBENT.items()):
    path = os.path.join(HERE, "instances", f"prob_{inst}.json")
    prob = json.load(open(path))
    t0 = time.monotonic()
    try:
        out = mip_floor(prob)
    except Exception as e:  # noqa: BLE001 -- size-limited license etc.: report and move on
        print(f"prob_{inst}: MIP failed ({e})")
        continue
    if out is None:
        print(f"prob_{inst}: no MIP solution")
        continue
    bound, gap = out
    verdict = "AT FLOOR" if inc <= bound * 1.02 + 1 else f"REALIZATION GAP {inc / max(bound, 1e-9):.2f}x"
    print(f"prob_{inst}: incumbent={inc}  mip_floor={bound:.0f} (gap {gap * 100:.1f}%)  "
          f"[{time.monotonic() - t0:.1f}s]  -> {verdict}")
