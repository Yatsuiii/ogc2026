"""Is prob_40's +4% a real regression from the numpy change, or just timing jitter?
The engine is wall-clock-sliced -> timing-dependent -> run-to-run variance even with no rng.
Run prob_40 @90s: OLD twice, NEW twice. If the OLD-NEW gap is within the within-condition
spread, +4% is noise (change is safe). If within-condition spread ~0, +4% is real."""
import json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility
_np=M.np
prob=json.load(open("dev/instances2/prob_40.json"))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"]); bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
def run(use_np):
    M.np=_np if use_np else None; M._MAX_CANDIDATES_PER_ORIENT=16
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+90)
        r=check_feasibility(prob,sol)
    return r["objective"],r["obj1"]
for label,flag in [("OLD#1",False),("OLD#2",False),("NEW#1",True),("NEW#2",True)]:
    o,z=run(flag); print(f"prob_40 @90s {label}: obj={o:.0f} Z1={z:.0f}")
