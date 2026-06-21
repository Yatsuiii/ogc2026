"""LAHC v2: seed from a strong ENGINE solution, incremental per-bay re-decode, keep-best
tracks the literal engine solution as floor. Reports the 3 numbers that decide the bet:
  engine seed obj | decode-of-seed obj (decoder quality gap) | LAHC best obj.
Env: INST, SEED_T (engine seed seconds), T (lahc seconds)."""
import json, os, sys, time, random
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils, baseline_greedy as bg
from utils import Bay, check_feasibility

INST=os.environ.get("INST","38"); SEED_T=float(os.environ.get("SEED_T","60")); T=float(os.environ.get("T","90"))
prob=json.load(open(os.path.join(os.path.dirname(__file__),"instances2",f"prob_{INST}.json")))
bd=prob["blocks"]; w=prob["weights"]; w1,w2,w3=w["w1"],w["w2"],w["w3"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]; n_bays=len(bays); n=len(bd)

def decode_bay(j, blist):
    """Independent per-bay lean first-feasible decode, gated feasible. Returns list of a-dicts."""
    bp=[]; out=[]; a_local={}; bay=bays[j]
    for bid in blist:
        bdat=bd[bid]; chosen=None
        for oi in range(len(bdat["shape"])):
            bb=bg._block_bbox(bdat,oi)
            if bb[2]-bb[0]>bay.width+1e-6 or bb[3]-bb[1]>bay.height+1e-6: continue
            bs=[(a["entry"],a["exit"]) for a in out]
            for (px,py) in bg._candidate_positions(bay.width,bay.height,bp,bb):
                blk=M.Block(bid,bdat,px,py,oi)
                if not bay.contains_block(blk): continue
                e,x=bg._find_earliest_slot(blk,bay,bp,bs,bdat["release_time"],bdat["processing_time"])
                if e is None: continue
                a={"block_id":bid,"bay_id":j,"x":px,"y":py,"orient_idx":oi,"entry":e,"exit":x}
                if M._incr_feasible_insert(prob,bays,a_local,bid,a): chosen=a; break
            if chosen: break
        if chosen is None: continue  # drop (rare); keep-best floor protects us
        bp.append(M.Block(bid,bd[bid],chosen["x"],chosen["y"],chosen["orient_idx"])); out.append(chosen); a_local[bid]=chosen
    return out

def obj_of(decoded):
    assigns={a["block_id"]:a for bayl in decoded for a in bayl}
    with redirect_stdout(StringIO()): r=check_feasibility(prob,{"operations":M._build_operations(assigns)})
    if not r["feasible"] or len(assigns)<n: return 1e18,{}
    return r["objective"],{bid:max(0,assigns[bid]["exit"]-bd[bid]["due_date"]) for bid in assigns}

# 1) strong engine seed from trivial
triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
with redirect_stdout(StringIO()):
    r0=check_feasibility(prob,triv)
    seed_sol,_=M._reinsertion_engine(prob,bays,bd,bw,w1,w2,w3,a,bp,bs,bl,r0["objective"],time.monotonic()+SEED_T)
    rs=check_feasibility(prob,seed_sol)
seed_obj=rs["objective"]; a_seed,_,_,_=M._parse_solution(prob,seed_sol)
lists=[[] for _ in range(n_bays)]
for bid in sorted(a_seed,key=lambda b:a_seed[b]["entry"]): lists[a_seed[bid]["bay_id"]].append(bid)
decoded=[decode_bay(j,lists[j]) for j in range(n_bays)]
cur_obj,tard=obj_of(decoded)
print(f"prob_{INST}: engine seed obj={seed_obj:.0f}  | decode-of-seed obj={cur_obj:.0f}  (decoder gap {100*(cur_obj-seed_obj)/seed_obj:+.1f}%)")

# 2) LAHC, incremental per-bay re-decode, keep-best floored by the engine solution
rng=random.Random(7); L=40; hist=[cur_obj]*L; it=0; best_obj=min(cur_obj,seed_obj); t0=time.monotonic()
while time.monotonic()-t0<T:
    nl=[l[:] for l in lists]; nd=[d[:] for d in decoded]
    cands=[b for b in tard if tard[b]>0] or list(range(n)); b=rng.choice(cands)
    sj=next(j for j in range(n_bays) if b in nl[j]); nl[sj].remove(b)
    if rng.random()<0.5: tj=rng.randrange(n_bays); nl[tj].insert(rng.randint(0,len(nl[tj])),b); dirty={sj,tj}
    else: nl[sj].insert(rng.randint(0,len(nl[sj])),b); dirty={sj}
    for j in dirty: nd[j]=decode_bay(j,nl[j])
    co,ct=obj_of(nd); v=it%L
    if co<=hist[v] or co<=cur_obj:
        lists,decoded,cur_obj=nl,nd,co
        if ct: tard=ct
    hist[v]=cur_obj
    if cur_obj<best_obj: best_obj=cur_obj
    it+=1
print(f"  LAHC {it} moves in {T:.0f}s: best decoded obj={best_obj:.0f}")
print(f"  >>> vs engine seed: {100*(best_obj-seed_obj)/seed_obj:+.1f}%   (negative = LAHC beat the engine)")
