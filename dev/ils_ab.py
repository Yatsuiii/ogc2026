"""v16 A/B: current time-sliced engine (ILS off) vs convergence-driven keep-best ILS (on).
Interleaved OFF,ON,OFF,ON to cancel thermal drift; bare engine from trivial (bypasses baseline
overrun). Reports per-condition median/min/max (is ILS less noisy?) and the OFF->ON median
delta (does ILS match-or-beat at fixed wall-clock?). Env INST/DIR/T/REPS."""
import json, os, sys, time, statistics
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility
INST=os.environ.get("INST","38"); DIR=os.environ.get("DIR","instances2")
T=float(os.environ.get("T","70")); REPS=int(os.environ.get("REPS","3"))
prob=json.load(open(os.path.join(os.path.dirname(__file__),DIR,f"prob_{INST}.json")))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]

def run(ils):
    M._ILS=ils; M._MAX_CANDIDATES_PER_ORIENT=16
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+T)
        r=check_feasibility(prob,sol)
    return r["objective"], r["feasible"]

OFF=[]; ON=[]
for i in range(REPS):
    o,fo=run(False); n,fn=run(True)
    OFF.append(o); ON.append(n)
    assert fo and fn, f"infeasible! off={fo} on={fn}"
def st(xs): return f"median={statistics.median(xs):.0f} min={min(xs):.0f} max={max(xs):.0f} spread={100*(max(xs)-min(xs))/min(xs):.1f}%"
print(f"=== v16 ILS A/B: prob_{INST} bare engine @{T:.0f}s x{REPS} interleaved ===")
print(f"  OFF (sliced): {st(OFF)}")
print(f"  ON  (ILS)   : {st(ON)}")
print(f"  >>> ON vs OFF (medians): {100*(statistics.median(ON)-statistics.median(OFF))/statistics.median(OFF):+.1f}%  (neg = ILS better)")
