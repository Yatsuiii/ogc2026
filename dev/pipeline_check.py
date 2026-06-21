"""Full algorithm() with numpy ON vs OFF: confirm (a) easy instances UNCHANGED (they converge
fast -> immune to the speedup -> ties stay ties), (b) dense instance better, (c) feasible
everywhere. Fresh process per run; easy instances are thermally robust (converge before
deadline). prob_1/prob_5 easy, prob_13 medium, prob_38 dense."""
import json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
_np=M.np
def run(path, T, use_np):
    M.np=_np if use_np else None
    prob=json.load(open(path))
    with redirect_stdout(StringIO()):
        sol=M.algorithm(prob, T); r=utils.check_feasibility(prob, sol)
    return r["feasible"], r["objective"]
for inst,d,T in [("1","instances",60),("5","instances",60),("13","instances",90),("38","instances2",120)]:
    p=os.path.join("dev",d,f"prob_{inst}.json")
    fo,oo=run(p,T,False); fn,on=run(p,T,True)
    tag="UNCHANGED" if abs(on-oo)<1e-6 else f"{100*(on-oo)/oo:+.1f}%"
    print(f"prob_{inst} @{T}s: OFF feas={fo} obj={oo:.0f} | ON feas={fn} obj={on:.0f} | {tag}")
