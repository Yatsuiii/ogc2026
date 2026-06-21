"""Throughput lever: does FASTER placement (fewer scored candidates) let the engine descend
DEEPER in fixed wall-clock? Core _reinsertion_engine is deterministic (no rng), so varying
only _MAX_CANDIDATES_PER_ORIENT at fixed budget is a clean, noise-free A/B. Env INST/DIR/T."""
import json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility

INST=os.environ.get("INST","38"); DIR=os.environ.get("DIR","instances2"); T=float(os.environ.get("T","90"))
prob=json.load(open(os.path.join(os.path.dirname(__file__),DIR,f"prob_{INST}.json")))
bd=prob["blocks"]; w=prob["weights"]; w1,w2,w3=w["w1"],w["w2"],w["w3"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]

def run(cap):
    M._MAX_CANDIDATES_PER_ORIENT = cap
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
    t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w1,w2,w3,a,bp,bs,bl,r0["objective"],t+T)
        r=check_feasibility(prob,sol)
    return r["objective"], r["obj1"], r["feasible"]

print(f"=== speed A/B: prob_{INST} ({len(bd)}b/{len(bays)}bay) engine_t={T:.0f}s (deterministic core) ===")
base=None
for cap in [16, 8, 4, 2]:
    obj,z1,ok=run(cap)
    if base is None: base=obj
    print(f"  MAX_CAND={cap:2d}: obj={obj:.0f}  Z1={z1:.0f}  feasible={ok}  ({100*(obj-base)/base:+.1f}% vs cap16)")
