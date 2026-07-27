"""Measure the headroom for a PER-LAYER AABB prefilter inside check_entry.

The block-level prefilter (utils line 687) already skips non-overlapping blocks. This probe
counts, among the layer-pairs that currently reach the shapely intersection, how many have
DISJOINT per-layer bounding boxes -- those are guaranteed-empty intersections a per-layer
prefilter would skip byte-identically. It also asserts a sample of "skippable" pairs really
do produce an empty intersection (sanity: disjoint AABB => disjoint polygons).

Run: python dev/probe_check_entry.py
"""
import json, sys, time, importlib.util
from io import StringIO
from contextlib import redirect_stdout

sub = "archive/submissions/submission_v16"; sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils
from utils import Bay, EntryObstruction, _poly_from_verts, _bounding_box, _bb_overlap

N = {"inter": 0, "skippable": 0, "checked_empty": 0, "checked_nonempty_BUG": 0}
_orig_check_entry = utils.check_entry


def _scan_exist(new_polys, new_lbb, new_layers, exist, fast):
    """Process one existing block's layer-pairs; count skippable ones; return obstructions."""
    out = []
    exist_layers = exist.layers_at_pos()
    n_exist = len(exist_layers)
    for k, poly_new in enumerate(new_polys):
        if poly_new is None:
            continue
        for j in range(k, n_exist):
            poly_exist = _poly_from_verts(exist_layers[j])
            if poly_exist is None:
                continue
            N["inter"] += 1
            if not _bb_overlap(new_lbb[k], _bounding_box(exist_layers[j])):
                N["skippable"] += 1
                if N["skippable"] % 50 == 0:  # sanity-sample: disjoint AABB must be empty
                    si = poly_new.intersection(poly_exist)
                    key = "checked_empty" if (si.is_empty or si.area <= 0) else "checked_nonempty_BUG"
                    N[key] += 1
            inter = poly_new.intersection(poly_exist)
            if not inter.is_empty and inter.area > 0:
                out.append(EntryObstruction(existing_block=exist, new_layer=k,
                                            exist_layer=j, intersection=inter))
                if fast:
                    return out
    return out


def instrumented_check_entry(bay, blocks, new_block, fast=False):
    """Mirror of utils.check_entry, instrumented to count per-layer-bbox-disjoint pairs."""
    if not bay.contains_block(new_block):
        return _orig_check_entry(bay, blocks, new_block, fast)  # boundary path unchanged
    new_layers = new_block.layers_at_pos()
    new_bbox = new_block.bounding_rect()
    new_polys = [_poly_from_verts(v) for v in new_layers]
    new_lbb = [_bounding_box(v) for v in new_layers]
    results = []
    for exist in blocks:
        if not _bb_overlap(new_bbox, exist.bounding_rect()):
            continue
        obs = _scan_exist(new_polys, new_lbb, new_layers, exist, fast)
        if fast and obs:
            return obs
        results.extend(obs)
    return results


utils.check_entry = instrumented_check_entry

prob = json.load(open("dev/instances2/prob_38.json"))
bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT = 16

triv = M._trivial_feasible(prob)
a, bp, bs, bl = M._parse_solution(prob, triv)
with redirect_stdout(StringIO()):
    r0 = utils.check_feasibility(prob, triv)
    M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                          a, bp, bs, bl, r0["objective"], time.monotonic() + 20)

inter = N["inter"]; skip = N["skippable"]
print(f"intersections reached:        {inter}")
print(f"per-layer-bbox disjoint:      {skip}  ({100*skip/max(inter,1):.1f}% skippable byte-identically)")
print(f"sanity checked-empty:         {N['checked_empty']}   NON-empty BUGS: {N['checked_nonempty_BUG']}")
