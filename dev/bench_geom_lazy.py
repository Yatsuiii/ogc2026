"""Is the per-layer prefilter dead, or just my EAGER implementation? Bench a LAZY variant that
mirrors the original's structure exactly (build new-block polys/bboxes only once a block survives
the block-level AABB filter; cache exist-layer bboxes per block) and adds nothing but the per-layer
skip. Compared to orig and to the eager v18 fast version, on the same captured entry workload.

Run: python dev/bench_geom_lazy.py
"""
import json, sys, time, importlib.util
from io import StringIO
from contextlib import redirect_stdout

sub = "archive/submissions/submission_v18"; sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils
from utils import Bay
import baseline_greedy as bg

_pfv = M._identity_poly_from_verts
_bb = utils._bb_overlap
_box = utils._bounding_box
_EO = utils.EntryObstruction
_oon = M._overlap_or_none


def _lazy_scan(new_polys, new_lbb, exist, fast):
    exist_layers = exist.layers_at_pos()
    exist_polys = [_pfv(v) for v in exist_layers]
    exist_lbb = [_box(v) if p is not None else None for v, p in zip(exist_layers, exist_polys)]
    out = []
    for k, pn in enumerate(new_polys):
        if pn is None:
            continue
        for j in range(k, len(exist_polys)):
            pe = exist_polys[j]
            if pe is None or not _bb(new_lbb[k], exist_lbb[j]):
                continue
            inter = _oon(pn, pe)
            if inter is None:
                continue
            out.append(_EO(existing_block=exist, new_layer=k, exist_layer=j, intersection=inter))
            if fast:
                return out
    return out


def lazy_entry(bay, blocks, new_block, fast=False):
    if not bay.contains_block(new_block):
        return M._orig_check_entry(bay, blocks, new_block, fast)
    new_layers = new_block.layers_at_pos()
    new_bbox = new_block.bounding_rect()
    new_polys = new_lbb = None
    results = []
    for exist in blocks:
        if not _bb(new_bbox, exist.bounding_rect()):
            continue
        if new_polys is None:  # lazy: build new-block polys/bboxes only on first surviving block
            new_polys = [_pfv(v) for v in new_layers]
            new_lbb = [_box(v) if p is not None else None for v, p in zip(new_layers, new_polys)]
        obs = _lazy_scan(new_polys, new_lbb, exist, fast)
        if obs and fast:
            return obs
        results.extend(obs)
    return results


CAP = []


def _cap(*a, **k):
    if len(CAP) < 8000:
        CAP.append((a, k))
    return M._fast_check_entry(*a, **k)


for _ns in (M, bg):
    _ns.check_entry = _cap

prob = json.load(open("dev/instances2/prob_38.json"))
bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT = 16
triv = M._trivial_feasible(prob)
a, bp, bs, bl = M._parse_solution(prob, triv)
with redirect_stdout(StringIO()):
    r0 = utils.check_feasibility(prob, triv)
    M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                          a, bp, bs, bl, r0["objective"], time.monotonic() + 8)

# correctness: lazy must match orig on the captured args
mis = sum(1 for args, kw in CAP
          if tuple((o.existing_block.block_id, o.new_layer, o.exist_layer) for o in lazy_entry(*args, **kw))
          != tuple((o.existing_block.block_id, o.new_layer, o.exist_layer) for o in M._orig_check_entry(*args, **kw)))


def _t(fn, reps):
    s = time.perf_counter()
    for _ in range(reps):
        for args, kw in CAP:
            fn(*args, **kw)
    return time.perf_counter() - s


to = tf = tl = 0.0
for _ in range(6):
    to += _t(M._orig_check_entry, 12)
    tf += _t(M._fast_check_entry, 12)
    tl += _t(lazy_entry, 12)
print(f"captured entry calls: {len(CAP)},  lazy-vs-orig mismatches: {mis}")
print(f"orig {to:.3f}s | eager(v18) {tf:.3f}s ({100*(to-tf)/to:+.1f}%) | lazy {tl:.3f}s ({100*(to-tl)/to:+.1f}%)")
