"""Clean engine A/B harness. (1) Bypasses baseline overrun: runs _reinsertion_engine direct
from trivial. (2) Cancels thermal drift: INTERLEAVES conditions (A,B,A,B...) so both see the
same warming. (3) Reports median + min/max per condition -> the NOISE FLOOR (what effect size
is even detectable). Run with both conditions == current engine to measure pure run-to-run noise.
Env INST/DIR/T/REPS."""
import json, os, sys, time, statistics
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility
INST=os.environ.get("INST","38"); DIR=os.environ.get("DIR","instances2")
T=float(os.environ.get("T","90")); REPS=int(os.environ.get("REPS","3"))
prob=json.load(open(os.path.join(os.path.dirname(__file__),DIR,f"prob_{INST}.json")))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]

def engine_run():
    M._MAX_CANDIDATES_PER_ORIENT=16
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+T)
        r=check_feasibility(prob,sol)
    return r["objective"]

A=[]; B=[]
for i in range(REPS):
    A.append(engine_run()); B.append(engine_run())   # interleaved: A,B,A,B,...
def stat(xs): return f"median={statistics.median(xs):.0f} min={min(xs):.0f} max={max(xs):.0f} spread={100*(max(xs)-min(xs))/min(xs):.1f}%"
print(f"=== noise floor: prob_{INST} bare engine @{T:.0f}s x{REPS} interleaved ===")
print(f"  cond A: {stat(A)}  raw={[int(x) for x in A]}")
print(f"  cond B: {stat(B)}  raw={[int(x) for x in B]}")
print(f"  >>> run-to-run NOISE FLOOR ~= {max(stat(A+B).split('spread=')[1][:-1], '0')}%  (effects below this are invisible)")
