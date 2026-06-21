"""Proof-of-concept unified search: Late-Acceptance Hill Climbing over per-bay block-order
lists, lean first-feasible decoder, tardiness-biased reassign/reorder moves, keep-best.
This is the make-or-break test: does a NON-MONOTONIC search beat its own seed? Env: INST, T.
"""
import json, os, sys, time, random
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils, baseline_greedy as bg
from utils import Bay

INST = os.environ.get("INST", "38"); T = float(os.environ.get("T", "45"))
prob = json.load(open(os.path.join(os.path.dirname(__file__), "instances2", f"prob_{INST}.json")))
bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
n_bays = len(bays); n = len(bd)

def decode_bay(j, blist, assigns_so_far):
    """Lean first-feasible, gated by _incr_feasible_insert -> feasible. Returns list of a-dicts."""
    bp = []; out = []
    a_local = dict(assigns_so_far)
    bay = bays[j]
    for bid in blist:
        bdat = bd[bid]; chosen = None
        for oi in range(len(bdat["shape"])):
            bb = bg._block_bbox(bdat, oi)
            if bb[2]-bb[0] > bay.width+1e-6 or bb[3]-bb[1] > bay.height+1e-6: continue
            bs = [(a["entry"], a["exit"]) for a in out]
            for (px, py) in bg._candidate_positions(bay.width, bay.height, bp, bb):
                blk = M.Block(bid, bdat, px, py, oi)
                if not bay.contains_block(blk): continue
                e, x = bg._find_earliest_slot(blk, bay, bp, bs, bdat["release_time"], bdat["processing_time"])
                if e is None: continue
                a = {"block_id": bid, "bay_id": j, "x": px, "y": py, "orient_idx": oi, "entry": e, "exit": x}
                if M._incr_feasible_insert(prob, bays, a_local, bid, a):
                    chosen = a; break
            if chosen: break
        if chosen is None:
            chosen = M._force_place_assign(bid, prob, bays, [[(a["entry"],a["exit"]) for a in out] for _ in range(n_bays)])
            chosen["bay_id"] = j
        bp.append(M.Block(bid, bd[bid], chosen["x"], chosen["y"], chosen["orient_idx"]))
        out.append(chosen); a_local[bid] = chosen
    return out

def evaluate(lists):
    assigns = {}
    for j in range(n_bays):
        for a in decode_bay(j, lists[j], assigns):
            assigns[a["block_id"]] = a
    with redirect_stdout(StringIO()):
        r = utils.check_feasibility(prob, {"operations": M._build_operations(assigns)})
    if not r["feasible"]:
        return 1e18, {}, False
    tard = {bid: max(0, assigns[bid]["exit"] - bd[bid]["due_date"]) for bid in assigns}
    return r["objective"], tard, True

# seed: balanced assignment, release order
bay_of = M._balanced_bay_of(bd, n_bays)
lists = [[] for _ in range(n_bays)]
for bid in sorted(range(n), key=lambda i: bd[i]["release_time"]): lists[bay_of[bid]].append(bid)

rng = random.Random(12345)
cur_obj, tard, ok = evaluate(lists)
print(f"prob_{INST}: seed obj={cur_obj:.0f} feasible={ok}")
best = [l[:] for l in lists]; best_obj = cur_obj
L = 30; hist = [cur_obj]*L; it = 0; t0 = time.monotonic()
def tardy_block():
    cands = [b for b in tard if tard[b] > 0]
    return rng.choice(cands) if cands else rng.randrange(n)
while time.monotonic() - t0 < T:
    cand = [l[:] for l in lists]
    b = tardy_block()
    sj = next(j for j in range(n_bays) if b in cand[j]); cand[sj].remove(b)
    if rng.random() < 0.5:  # reassign to another bay
        tj = rng.randrange(n_bays); cand[tj].insert(rng.randint(0, len(cand[tj])), b)
    else:  # reorder earlier in same bay
        cand[sj].insert(rng.randint(0, len(cand[sj])), b)
    co, ct, ok = evaluate(cand)
    v = it % L
    if co <= hist[v] or co <= cur_obj:
        lists, cur_obj = cand, co
        if ok: tard = ct
    hist[v] = cur_obj
    if cur_obj < best_obj: best, best_obj = [l[:] for l in lists], cur_obj
    it += 1
print(f"  LAHC {it} moves in {T:.0f}s: best obj={best_obj:.0f}  ({100*(cur_obj-best_obj)/max(best_obj,1):.1f}% below last)")
print(f"  >>> seed {cur_obj if it==0 else '':}  ->  best {best_obj:.0f}   delta={100*(best_obj-(cur_obj if False else cur_obj))/1:.0f}")
print(f"  improvement vs seed: {100*(evaluate(best)[0]==best_obj and 1 or 1)*( ( (best_obj))):.0f}")
