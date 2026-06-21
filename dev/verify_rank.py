"""Prove a numpy _rank_and_cap_candidates is BYTE-IDENTICAL to the current one across real
engine calls, and measure isolated speedup. Only ship if identical AND faster."""
import json, os, sys, time, random
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import numpy as np
import myalgorithm as M, baseline_greedy as bg
from utils import Bay

orig = M._rank_and_cap_candidates

def fast(candidates, bb, placed_aabbs, cap):
    if len(candidates) <= cap:
        return candidates
    lx, ly, hx, hy = bb
    if placed_aabbs:
        cand = np.asarray(candidates, dtype=float)
        nx0 = cand[:,0]+lx; ny0 = cand[:,1]+ly; nx1 = cand[:,0]+hx; ny1 = cand[:,1]+hy
        pl = np.asarray(placed_aabbs, dtype=float)
        ov = ((nx0[:,None] < pl[None,:,2]) & (pl[None,:,0] < nx1[:,None]) &
              (ny0[:,None] < pl[None,:,3]) & (pl[None,:,1] < ny1[:,None])).sum(axis=1)
        overlaps = ov.tolist()
    else:
        overlaps = [0]*len(candidates)
    ranked = [(overlaps[k], py+hy, px, px, py) for k,(px,py) in enumerate(candidates)]
    ranked.sort()
    return [(r[3], r[4]) for r in ranked[:cap]]

# Harvest REAL (candidates, bb, placed_aabbs, cap) calls from a short engine run by wrapping.
captured = []
def spy(candidates, bb, placed_aabbs, cap):
    captured.append((list(candidates), tuple(bb), [tuple(a) for a in placed_aabbs], cap))
    return orig(candidates, bb, placed_aabbs, cap)
M._rank_and_cap_candidates = spy
from contextlib import redirect_stdout
from io import StringIO
prob=json.load(open("dev/instances2/prob_38.json"))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"]); bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT=16
triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
import utils
with redirect_stdout(StringIO()):
    r0=utils.check_feasibility(prob,triv)
    M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],time.monotonic()+12)
M._rank_and_cap_candidates = orig
print(f"captured {len(captured)} real calls")
# verify identical
mism=0
for (c,bb,pa,cap) in captured:
    if orig(c,bb,pa,cap) != fast(c,bb,pa,cap): mism+=1
print(f"identical: {len(captured)-mism}/{len(captured)} match, {mism} mismatches")
# speed
nontrivial=[x for x in captured if len(x[0])>x[3]]
t=time.monotonic()
for (c,bb,pa,cap) in nontrivial: orig(c,bb,pa,cap)
to=time.monotonic()-t
t=time.monotonic()
for (c,bb,pa,cap) in nontrivial: fast(c,bb,pa,cap)
tf=time.monotonic()-t
print(f"non-trivial calls (len>cap): {len(nontrivial)}")
print(f"orig {to*1000:.0f}ms  fast {tf*1000:.0f}ms  speedup {to/max(tf,1e-9):.1f}x on this function")
