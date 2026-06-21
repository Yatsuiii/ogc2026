"""Does the cap-8 throughput win SURVIVE a longer budget (transfer-to-server proxy) and
REPLICATE on a second instance? cap16 vs cap8 at T=180 on prob_38 and prob_40, serial."""
import json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility
T=float(os.environ.get("T","180"))

def run(prob, bays, bd, bw, w, cap, budget):
    M._MAX_CANDIDATES_PER_ORIENT=cap
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv); t=time.monotonic()
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        sol,_=M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],t+budget)
        r=check_feasibility(prob,sol)
    return r["objective"], r["obj1"]

for inst,d in [("38","instances2"),("40","instances2")]:
    prob=json.load(open(os.path.join(os.path.dirname(__file__),d,f"prob_{inst}.json")))
    bd=prob["blocks"]; bw=M._bay_weights(prob["bays"]); bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
    o16,z16=run(prob,bays,bd,bw,prob["weights"],16,T)
    o8,z8=run(prob,bays,bd,bw,prob["weights"],8,T)
    print(f"prob_{inst} @T={T:.0f}s: cap16 obj={o16:.0f}(Z1={z16:.0f}) | cap8 obj={o8:.0f}(Z1={z8:.0f}) "
          f"| cap8 vs cap16: {100*(o8-o16)/o16:+.1f}%")
