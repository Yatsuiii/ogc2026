"""LAHC on the ENGINE's own one-block move (quality placement), with a diversifying
reassign-to-another-bay move + non-monotonic acceptance. Head-to-head from one seed:
  strict engine (control) vs LAHC engine (treatment), same extra budget. Env INST/SEED_T/T."""
import json, os, sys, time, random
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils, baseline_greedy as bg
from utils import Bay, check_feasibility

INST=os.environ.get("INST","38"); SEED_T=float(os.environ.get("SEED_T","45")); T=float(os.environ.get("T","60"))
prob=json.load(open(os.path.join(os.path.dirname(__file__),"instances2",f"prob_{INST}.json")))
bd=prob["blocks"]; w=prob["weights"]; w1,w2,w3=w["w1"],w["w2"],w["w3"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]; n_bays=len(bays); n=len(bd)

def true_obj(assigns):
    with redirect_stdout(StringIO()): r=check_feasibility(prob,{"operations":M._build_operations(assigns)})
    return r["objective"] if r["feasible"] else 1e18

# seed from engine
triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
with redirect_stdout(StringIO()):
    r0=check_feasibility(prob,triv)
    seed_sol,_=M._reinsertion_engine(prob,bays,bd,bw,w1,w2,w3,a,bp,bs,bl,r0["objective"],time.monotonic()+SEED_T)
seed_state=M._parse_solution(prob,seed_sol); seed_true=true_obj(seed_state[0])
print(f"prob_{INST}: engine seed (={SEED_T:.0f}s) true obj={seed_true:.0f}")

# CONTROL: more strict engine
a,bp,bs,bl=M._parse_solution(prob,seed_sol)
with redirect_stdout(StringIO()):
    csol,_=M._reinsertion_engine(prob,bays,bd,bw,w1,w2,w3,a,bp,bs,bl,true_obj(a) if False else seed_true,time.monotonic()+T)
ctrl=true_obj(M._parse_solution(prob,csol)[0])
print(f"  CONTROL  strict engine +{T:.0f}s: {ctrl:.0f}  ({100*(ctrl-seed_true)/seed_true:+.2f}%)")

# TREATMENT: LAHC on engine moves with reassign diversification
a,bp,bs,bl=M._parse_solution(prob,seed_sol); assigns=a
rng=random.Random(11); L=50; eps=0.35
cur=M._compute_objective_approx(prob,assigns,bl,bw); hist=[cur]*L; it=0
best_true=seed_true; best_snap=M._snapshot_state(assigns,bp,bs,bl); t0=time.monotonic()
def pick():
    tardy=[bid for bid,x in assigns.items() if x["exit"]>bd[bid]["due_date"]]
    return rng.choice(tardy) if tardy else rng.choice(list(assigns))
while time.monotonic()-t0<T:
    bid=pick(); old=M._remove_block(bid,assigns,bp,bs,bl,bd)
    if rng.random()<eps and n_bays>1:
        tj=rng.choice([j for j in range(n_bays) if j!=old["bay_id"]])
        new=M._try_place_block(bid,prob,bays,bp,bs,bl,bw,w1,w2,w3,restrict_bay=tj)
    else:
        new=M._try_place_block(bid,prob,bays,bp,bs,bl,bw,w1,w2,w3)
    if new is None or not M._incr_feasible_insert(prob,bays,assigns,bid,new):
        M._insert_block(old,bp,bs,bl,bd,assigns); hist[it%L]=cur; it+=1; continue
    M._insert_block(new,bp,bs,bl,bd,assigns)
    nobj=M._compute_objective_approx(prob,assigns,bl,bw); v=it%L
    if nobj<=hist[v] or nobj<=cur: cur=nobj
    else:
        M._remove_block(bid,assigns,bp,bs,bl,bd); M._insert_block(old,bp,bs,bl,bd,assigns)
    hist[v]=cur
    if it%30==0:
        tt=true_obj(assigns)
        if tt<best_true: best_true=tt; best_snap=M._snapshot_state(assigns,bp,bs,bl)
    it+=1
M._restore_state(best_snap,assigns,bp,bs,bl); final=true_obj(assigns)
best_true=min(best_true,final)
print(f"  TREATMENT LAHC-engine +{T:.0f}s ({it} moves): {best_true:.0f}  ({100*(best_true-seed_true)/seed_true:+.2f}%)")
print(f"  >>> LAHC vs strict: {100*(best_true-ctrl)/ctrl:+.2f}%   (negative = LAHC wins)")
