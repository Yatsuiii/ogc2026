"""Z1=0 tiebreak floor probe: how much of the shipped w2*Z2 + w3*Z3 is even reducible?

On Z1=0 instances the rank collapses to the geometry-constrained partition min w2*Z2 + w3*Z3. This
solves the GEOMETRY-FREE version exactly (assign each block to ANY bay; ignore packing, crane, and
Z1): x[i,j] binary, Z3 = Sigma_i (Smax_i - pref_i[bay]) is linear, Z2 = max bay-pair |u*load| diff
linearized with one continuous var. Its optimum is an OPTIMISTIC lower bound on the tiebreak (ignores
the constraints, so it can reach assignments a real solution cannot).

Read per instance:
  shipped ~= floor  -> tiebreak already near-optimal; no lever here (and P1's 11280 is likely stuck
                       for a real reason, not neglect).
  shipped >> floor  -> headroom EXISTS in principle; worth a feasibility-gated reach toward the MIP
                       target (the real test, since the floor ignores geometry/Z1).

Env: INST(2), DIR(instances), SUB(archive/submissions/submission_v26), T(40 pipeline budget), MIPT(30). Run: python dev/tiebreak_floor.py
"""
import json
import os
import sys
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

import gurobipy as gp
from gurobipy import GRB

HERE = os.path.dirname(os.path.abspath(__file__))
INST = os.environ.get("INST", "2")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances"))
SUB = os.environ.get("SUB", "archive/submissions/submission_v26")
T = float(os.environ.get("T", "40"))
MIPT = float(os.environ.get("MIPT", "30"))

sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402

prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
bd = prob["blocks"]
n = len(bd)
nb = len(prob["bays"])
w = prob["weights"]
w2, w3 = w["w2"], w["w3"]
u = M._bay_weights(prob["bays"])           # per-bay normalization weights
wl = [b["workload"] for b in bd]
pref = [b["bay_preferences"] for b in bd]   # pref[i][j] = score of bay j for block i
smax = [max(p) for p in pref]

# Shipped tiebreak (pipeline at budget T, Gurobi off so it is the pure heuristic).
os.environ["OGC_GUROBI"] = "0"
with redirect_stdout(StringIO()):
    sol = M.algorithm(prob, T)
    r = utils.check_feasibility(prob, sol)
ship_tb = w2 * r["obj2"] + w3 * r["obj3"]

# Geometry-free MIP floor: min w2*M + w3*Z3, M >= |u_j1*load_j1 - u_j2*load_j2| over bay pairs.
m = gp.Model("tiebreak")
m.Params.OutputFlag = 0
m.Params.TimeLimit = MIPT
x = m.addVars(n, nb, vtype=GRB.BINARY, name="x")
m.addConstrs((x.sum(i, "*") == 1 for i in range(n)), "assign")
load = [gp.quicksum(x[i, j] * wl[i] for i in range(n)) for j in range(nb)]
Mvar = m.addVar(lb=0.0, name="Zmax")
for j1 in range(nb):
    for j2 in range(nb):
        if j1 != j2:
            m.addConstr(Mvar >= u[j1] * load[j1] - u[j2] * load[j2])
z3 = gp.quicksum(x[i, j] * (smax[i] - pref[i][j]) for i in range(n) for j in range(nb))
m.setObjective(w2 * Mvar + w3 * z3, GRB.MINIMIZE)
m.optimize()

floor = m.ObjVal
bound = m.ObjBound
gap = 100.0 * (ship_tb - floor) / ship_tb if ship_tb else 0.0
print(f"=== tiebreak floor prob_{INST}: {n} blocks, {nb} bays, w2={w2} w3={w3} ===", flush=True)
print(f"  shipped: Z1={r['obj1']:.0f} Z2={r['obj2']:.0f} Z3={r['obj3']:.0f}  "
      f"tiebreak(w2*Z2+w3*Z3)={ship_tb:.0f}", flush=True)
print(f"  geometry-free MIP floor={floor:.0f} (proven bound {bound:.0f}, status={m.Status})  "
      f"OPTIMISTIC gap={gap:+.1f}%", flush=True)
verdict = ("near-optimal -> no tiebreak lever" if gap < 10 else
           "headroom -> feasibility-gated reach worth testing")
print(f"  --- {verdict} ---", flush=True)
