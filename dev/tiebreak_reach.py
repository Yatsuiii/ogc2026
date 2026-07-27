"""Tiebreak REACH kill-gate: is the optimistic MIP floor geometrically realizable while keeping Z1=0?

tiebreak_floor.py showed a 33-79% optimistic gap on Z1=0 instances, but the single-block PREF_RELOC
pass already proved single moves are geometry-blocked (0 accepted). This tests the stronger move set:
build the MIP TARGET assignment directly via M._assignment_start (the feasibility-gated forced-bay
builder -- it honors the target where geometry allows and falls back where it does not, which is
exactly a whole-instance relocation+swap reach), then let the engine settle, and re-check.

Read:
  realized tiebreak << shipped, Z1 stays 0  -> the headroom is REACHABLE -> the unified reassignment
                                               optimizer is a real, monotone, shippable lever.
  realized ~= shipped, or Z1 > 0            -> geometry/Z1 bound the tiebreak too -> dead (confirms
                                               the PREF_RELOC prior at whole-instance scale).

Env: INST(2), DIR(instances), SUB(archive/submissions/submission_v26), T(40 pipeline), MIPT(30), ENG(20 settle).
Run: python dev/tiebreak_reach.py
"""
import json
import os
import sys
import time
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
ENG = float(os.environ.get("ENG", "20"))

sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402
from utils import Bay  # noqa: E402

prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
bd = prob["blocks"]
n = len(bd)
nb = len(prob["bays"])
w = prob["weights"]
w1, w2, w3 = w["w1"], w["w2"], w["w3"]
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bw = M._bay_weights(prob["bays"])
wl = [b["workload"] for b in bd]
pref = [b["bay_preferences"] for b in bd]
smax = [max(p) for p in pref]


def _mip_target():
    """Geometry-free min w2*Z2 + w3*Z3 -> target bay_of and the floor value."""
    m = gp.Model("tb")
    m.Params.OutputFlag = 0
    m.Params.TimeLimit = MIPT
    x = m.addVars(n, nb, vtype=GRB.BINARY, name="x")
    m.addConstrs((x.sum(i, "*") == 1 for i in range(n)), "a")
    load = [gp.quicksum(x[i, j] * wl[i] for i in range(n)) for j in range(nb)]
    Mv = m.addVar(lb=0.0)
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                m.addConstr(Mv >= bw[j1] * load[j1] - bw[j2] * load[j2])
    z3 = gp.quicksum(x[i, j] * (smax[i] - pref[i][j]) for i in range(n) for j in range(nb))
    m.setObjective(w2 * Mv + w3 * z3, GRB.MINIMIZE)
    m.optimize()
    bay_of = {i: max(range(nb), key=lambda j: x[i, j].X) for i in range(n)}
    return bay_of, m.ObjVal


os.environ["OGC_GUROBI"] = "0"
with redirect_stdout(StringIO()):
    ship = M.algorithm(prob, T)
    rs = utils.check_feasibility(prob, ship)
ship_tb = w2 * rs["obj2"] + w3 * rs["obj3"]

bay_of, floor = _mip_target()

with redirect_stdout(StringIO()):
    state = M._assignment_start(prob, bays, bd, bw, w1, w2, w3, bay_of, time.monotonic() + 120)
    realized = {"feasible": False}
    if state is not None:
        a, bp, bs, bl = state
        r0 = utils.check_feasibility(prob, {"operations": M._build_operations(a)})
        if r0["feasible"]:
            sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w1, w2, w3,
                                           a, bp, bs, bl, r0["objective"], time.monotonic() + ENG)
            realized = utils.check_feasibility(prob, sol)

print(f"=== tiebreak REACH prob_{INST}: {n} blocks, {nb} bays ===", flush=True)
print(f"  shipped : Z1={rs['obj1']:.0f} Z2={rs['obj2']:.0f} Z3={rs['obj3']:.0f}  tiebreak={ship_tb:.0f}",
      flush=True)
print(f"  floor   : geometry-free MIP = {floor:.0f}", flush=True)
if realized.get("feasible"):
    rz_tb = w2 * realized["obj2"] + w3 * realized["obj3"]
    realized_gain = 100.0 * (ship_tb - rz_tb) / ship_tb if ship_tb else 0.0
    z1_note = "Z1 STAYS 0" if realized["obj1"] == 0 else f"Z1 BROKE -> {realized['obj1']:.0f}"
    print(f"  realized: Z1={realized['obj1']:.0f} Z2={realized['obj2']:.0f} Z3={realized['obj3']:.0f}  "
          f"tiebreak={rz_tb:.0f}  [{z1_note}]", flush=True)
    print(f"  --- realized gain vs shipped = {realized_gain:+.1f}%  "
          f"({'REACHABLE -> build' if realized_gain > 8 and realized['obj1'] == 0 else 'geometry/Z1-bound -> dead'}) ---",
          flush=True)
else:
    print("  realized: MIP target could not be built feasibly -> geometry-bound -> dead", flush=True)
