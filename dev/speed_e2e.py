"""End-to-end: does the numpy-ranked engine reach a LOWER obj at the SAME wall-clock?
Per-call result is verified identical, so any gain is pure throughput. Compares the CURRENT
(optimized) myalgorithm against a baseline by toggling np off (forces the pure-Python path =
the old behavior) vs np on. Deterministic core -> clean. prob_38 + prob_40 at 90s and 150s."""
import json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility
_np = M.np

def run(prob, bays, bd, bw, w, budget, use_np):
    M.np = _np if use_np else None   # None -> pure-Python ranking == old code path
    M._MAX_CANDIDATES_PER_ORIENT = 16
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+budget)
        r=check_feasibility(prob,sol)
    return r["objective"], r["obj1"]

for inst in ["38","40"]:
    prob=json.load(open(os.path.join(os.path.dirname(__file__),"instances2",f"prob_{inst}.json")))
    bd=prob["blocks"]; bw=M._bay_weights(prob["bays"]); bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
    for T in [90, 150]:
        oo,zo=run(prob,bays,bd,bw,prob["weights"],T,False)
        on,zn=run(prob,bays,bd,bw,prob["weights"],T,True)
        print(f"prob_{inst} @{T}s: OLD obj={oo:.0f}(Z1={zo:.0f}) | NEW obj={on:.0f}(Z1={zn:.0f}) | NEW vs OLD: {100*(on-oo)/oo:+.1f}%")
