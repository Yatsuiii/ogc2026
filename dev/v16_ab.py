"""v16 (bounding_rect memoization) vs v15, bare engine, interleaved to cancel thermal drift.
Confirms (a) FEASIBLE + same-or-equivalent objective (caching must not change results) and
(b) speedup -> deeper descent at fixed wall-clock. Imports v15 and v16 as separate modules."""
import json, os, sys, time, statistics, importlib.util
from contextlib import redirect_stdout
from io import StringIO
def load(name, path):
    spec=importlib.util.spec_from_file_location(name, path); m=importlib.util.module_from_spec(spec)
    sys.modules[name]=m; spec.loader.exec_module(m); return m
INST=os.environ.get("INST","38"); DIR=os.environ.get("DIR","instances2"); T=float(os.environ.get("T","70")); REPS=int(os.environ.get("REPS","3"))
prob=json.load(open(f"dev/{DIR}/prob_{INST}.json"))
def run(subdir):
    sys.path.insert(0, subdir)
    for mod in ["myalgorithm","utils","baseline_greedy","cpsat_repair","_legacy_greedy"]:
        sys.modules.pop(mod, None)
    M=load("myalgorithm", f"{subdir}/myalgorithm.py"); import utils
    bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"])
    from utils import Bay
    bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
    M._MAX_CANDIDATES_PER_ORIENT=16
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=utils.check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+T)
        r=utils.check_feasibility(prob,sol)
    sys.path.remove(subdir)
    return r["objective"], r["feasible"]
V15=[]; V16=[]
for i in range(REPS):
    o,fo=run("submission"); n,fn=run("archive/submissions/submission_v16")
    assert fo and fn, f"INFEASIBLE v15={fo} v16={fn}"
    V15.append(o); V16.append(n)
def st(xs): return f"median={statistics.median(xs):.0f} min={min(xs):.0f} max={max(xs):.0f}"
print(f"=== v16 bounding_rect-cache A/B: prob_{INST} bare engine @{T:.0f}s x{REPS} interleaved ===")
print(f"  v15: {st(V15)}")
print(f"  v16: {st(V16)}")
print(f"  >>> v16 vs v15 (medians): {100*(statistics.median(V16)-statistics.median(V15))/statistics.median(V15):+.1f}%  (neg = v16 deeper descent)")
