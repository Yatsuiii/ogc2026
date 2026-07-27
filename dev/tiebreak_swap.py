"""Fair tiebreak-reach kill-gate: target-guided, KEEP-BEST, MOVE+SWAP reach from the shipped solution.

The single-move PREF_RELOC pass was a no-op because a misplaced block's preferred bay is packed (no
room to insert). A SWAP frees room in the target bay as it fills it -- the degree of freedom never
tested. This starts from the shipped Z1=0 solution and, for each block the MIP wants elsewhere, tries
(a) a direct MOVE to its target bay, else (b) a SWAP with a cross-misplaced block in that bay. Every
change is gated by full check_feasibility and adopted only if the COMBINED objective strictly drops
(so Z1=0 is auto-protected -- w1 is huge -- and the result can never regress below shipped).

Read: accepts real moves -> tiebreak drops -> the unified reassignment optimizer is a live, monotone,
shippable lever (targets P1). ~0 accepted / no drop -> geometry truly bounds the tiebreak -> dead.

Env: INST(2), DIR(instances), SUB(archive/submissions/submission_v26), T(40), MIPT(30), PASSES(2). Run: python dev/tiebreak_swap.py
"""
import json
import os
import sys
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

_SOLVER = "gurobi" if importlib.util.find_spec("gurobipy") else "xpress"

HERE = os.path.dirname(os.path.abspath(__file__))
INST = os.environ.get("INST", "2")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances"))
SUB = os.environ.get("SUB", "archive/submissions/submission_v26")
T = float(os.environ.get("T", "40"))
MIPT = float(os.environ.get("MIPT", "30"))
PASSES = int(os.environ.get("PASSES", "2"))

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


def _obj(a):
    r = utils.check_feasibility(prob, {"operations": M._build_operations(a)})
    return r


def _mip_target_gurobi():
    import gurobipy as gp
    from gurobipy import GRB
    m = gp.Model("tb")
    m.Params.OutputFlag = 0
    m.Params.TimeLimit = MIPT
    x = m.addVars(n, nb, vtype=GRB.BINARY)
    m.addConstrs((x.sum(i, "*") == 1 for i in range(n)))
    load = [gp.quicksum(x[i, j] * wl[i] for i in range(n)) for j in range(nb)]
    Mv = m.addVar(lb=0.0)
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                m.addConstr(Mv >= bw[j1] * load[j1] - bw[j2] * load[j2])
    z3 = gp.quicksum(x[i, j] * (smax[i] - pref[i][j]) for i in range(n) for j in range(nb))
    m.setObjective(w2 * Mv + w3 * z3, GRB.MINIMIZE)
    m.optimize()
    return {i: max(range(nb), key=lambda j: x[i, j].X) for i in range(n)}


def _mip_target_xpress():
    import xpress as xp
    p = xp.problem()
    p.setControl("outputlog", 0)
    p.setControl("maxtime", -int(MIPT))
    p.setControl("miprelstop", 0.01)
    x = {(i, j): p.addVariable(vartype=xp.binary) for i in range(n) for j in range(nb)}
    load = [p.addVariable(lb=0.0) for _ in range(nb)]
    Mv = p.addVariable(lb=0.0)
    for i in range(n):
        p.addConstraint(xp.Sum(x[i, j] for j in range(nb)) == 1)
    for j in range(nb):
        p.addConstraint(load[j] == xp.Sum(x[i, j] * wl[i] for i in range(n)))
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                p.addConstraint(Mv >= bw[j1] * load[j1] - bw[j2] * load[j2])
    z3 = xp.Sum(x[i, j] * (smax[i] - pref[i][j]) for i in range(n) for j in range(nb))
    p.setObjective(w2 * Mv + w3 * z3, sense=xp.minimize)
    p.mipOptimize()
    if p.attributes.mipsols == 0:
        return {}
    return {i: max(range(nb), key=lambda j: p.getSolution(x[i, j])) for i in range(n)}


def _mip_target():
    return _mip_target_gurobi() if _SOLVER == "gurobi" else _mip_target_xpress()


def _place(bid, j, a, bp, bs, bl):
    """Try to position block bid in bay j against current state; return placement dict or None."""
    return M._try_place_block(bid, prob, bays, bp, bs, bl, bw, w1, w2, w3, restrict_bay=j)


os.environ["OGC_GUROBI"] = "0"
with redirect_stdout(StringIO()):
    ship = M.algorithm(prob, T)
    rs = utils.check_feasibility(prob, ship)
    target = _mip_target()
    a, bp, bs, bl = M._parse_solution(prob, ship)

ship_tb = w2 * rs["obj2"] + w3 * rs["obj3"]
best_obj = rs["objective"]
moves = swaps = 0

with redirect_stdout(StringIO()):
    for _ in range(PASSES):
        for i in list(a.keys()):
            ji = a[i]["bay_id"]
            ti = target[i]
            if ti == ji:
                continue
            # (a) direct MOVE i -> target bay
            old_i = M._remove_block(i, a, bp, bs, bl, bd)
            cand = _place(i, ti, a, bp, bs, bl)
            if cand is not None and M._incr_feasible_insert(prob, bays, a, i, cand):
                M._insert_block(cand, bp, bs, bl, bd, a)
                r = _obj(a)
                if r["feasible"] and r["objective"] < best_obj - 1e-6:
                    best_obj = r["objective"]
                    moves += 1
                    continue
                M._remove_block(i, a, bp, bs, bl, bd)
            # (b) SWAP i with a cross-misplaced k in the target bay
            done = False
            for k in [b for b in list(a.keys()) if a[b]["bay_id"] == ti and target[b] == ji]:
                old_k = M._remove_block(k, a, bp, bs, bl, bd)
                ci = _place(i, ti, a, bp, bs, bl)
                ok_i = ci is not None and M._incr_feasible_insert(prob, bays, a, i, ci)
                if ok_i:
                    M._insert_block(ci, bp, bs, bl, bd, a)
                ck = _place(k, ji, a, bp, bs, bl) if ok_i else None
                ok_k = ck is not None and M._incr_feasible_insert(prob, bays, a, k, ck)
                if ok_i and ok_k:
                    M._insert_block(ck, bp, bs, bl, bd, a)
                    r = _obj(a)
                    if r["feasible"] and r["objective"] < best_obj - 1e-6:
                        best_obj = r["objective"]
                        swaps += 1
                        done = True
                        break
                    M._remove_block(k, a, bp, bs, bl, bd)
                if ok_i:
                    M._remove_block(i, a, bp, bs, bl, bd)
                M._insert_block(old_k, bp, bs, bl, bd, a)
            if not done:
                M._insert_block(old_i, bp, bs, bl, bd, a)

rf = utils.check_feasibility(prob, {"operations": M._build_operations(a)})
fin_tb = w2 * rf["obj2"] + w3 * rf["obj3"]
gain = 100.0 * (ship_tb - fin_tb) / ship_tb if ship_tb else 0.0
print(f"=== tiebreak SWAP-reach prob_{INST}: {n} blocks, {nb} bays ===", flush=True)
print(f"  shipped : Z1={rs['obj1']:.0f} Z2={rs['obj2']:.0f} Z3={rs['obj3']:.0f}  tiebreak={ship_tb:.0f}",
      flush=True)
n_misplaced = sum(1 for i in range(n) if target[i] != M._parse_solution(prob, ship)[0][i]["bay_id"])
print(f"  MIP wants {n_misplaced}/{n} blocks moved; accepted: {moves} moves, {swaps} swaps", flush=True)
print(f"  final   : Z1={rf['obj1']:.0f} Z2={rf['obj2']:.0f} Z3={rf['obj3']:.0f}  tiebreak={fin_tb:.0f}  "
      f"feas={rf['feasible']}", flush=True)
print(f"  --- reach gain vs shipped = {gain:+.1f}%  "
      f"({'LIVE -> build' if gain > 8 and rf['obj1'] == 0 else 'geometry-bound -> dead'}) ---", flush=True)
