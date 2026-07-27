"""
The conversion test: turn a joint peak-window re-pack into a REAL solution.

For each tardy block b on an engine-converged incumbent:
  1. jointly re-pack (exact geometry) the blocks co-present at a time t inside
     b's zero-tardiness core, PLUS b -- same as peak_repack, but keeping the
     found placements;
  2. build a drop-in solution: window blocks get their new (x, y, orient),
     everyone else unchanged, b's entry moved to its core start (on-time exit);
  3. run the FULL shapely check_feasibility. Feasible + better objective =>
     a strictly improving move the converged engine could not find.

A nonzero conversion rate turns the geometry finding into a working repair
move (joint window re-pack) with measured Z1 deltas.
"""
import contextlib
import io
import os
import sys

from ogc_lib import ROOT, load, poly_area

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
from utils import check_feasibility  # noqa: E402
import pack  # noqa: E402  (imports myalgorithm -> compiled-geometry patch)
import peak_repack as PR  # noqa: E402


def _find_spot(blk, placed_layers, W, H):
    """Bottom-left exact-geometry spot for one block vs placed_layers.
    Returns (x, y, oi, layers) or None."""
    import math
    for oi in range(len(blk["shape"])):
        base = PR._layers_at(blk, oi, 0, 0)
        if not base:
            continue
        bx0, by0, bx1, by1 = PR._bbox([v for l in base for v in l])
        w, h = bx1 - bx0, by1 - by0
        if w > W + 1e-6 or h > H + 1e-6:
            continue
        for py in range(0, int(H - h) + 1, PR.GRID):
            for px in range(0, int(W - w) + 1, PR.GRID):
                x, y = math.ceil(px - bx0), math.ceil(py - by0)
                layers = PR._layers_at(blk, oi, x, y)
                if PR._fits_bay(layers, W, H) and not PR._conflicts(layers, placed_layers):
                    return (x, y, oi, layers)
    return None


def _pack_with_positions(blk_ids, prob, W, H):
    """Greedy exact-geometry packing that RETURNS placements {bid: (x, y, oi)}."""
    placed_layers = []
    placements = {}
    for bid in blk_ids:
        got = _find_spot(prob["blocks"][bid], placed_layers, W, H)
        if got is None:
            return None
        x, y, oi, layers = got
        placed_layers.append(layers)
        placements[bid] = (x, y, oi)
    return placements


def _dropin_solution(prob, asg, placements, b, entry_b):
    """Incumbent assignments with window blocks moved to `placements` and block b
    rescheduled to enter at entry_b (on-time)."""
    new_asg = {bid: dict(a) for bid, a in asg.items()}
    for bid, (x, y, oi) in placements.items():
        new_asg[bid]["x"] = x
        new_asg[bid]["y"] = y
        new_asg[bid]["orient_idx"] = oi
    p = prob["blocks"][b]["processing_time"]
    new_asg[b]["entry_time"] = entry_b
    new_asg[b]["exit_time"] = entry_b + p
    return {"operations": pack.bg._build_operations(list(new_asg.values()))}


def convert_instance(name, max_tardy=10, engine_budget=20):
    prob = load(name)
    out = PR._engine_incumbent(prob, engine_budget)
    if out is None:
        return None
    asg, r = out
    base_obj = r["objective"]
    tardy = sorted(
        (bid for bid, a in asg.items()
         if a["exit_time"] > prob["blocks"][bid]["due_date"]),
        key=lambda x: -(asg[x]["exit_time"] - prob["blocks"][x]["due_date"]))[:max_tardy]
    n_static = n_conv = 0
    best_delta = 0.0
    fail_stages: list[int] = []
    for b in tardy:
        blk = prob["blocks"][b]
        j = asg[b]["bay_id"]
        W, H = prob["bays"][j]["width"], prob["bays"][j]["height"]
        core_lo = max(blk["release_time"], blk["due_date"] - blk["processing_time"])
        core_hi = min(blk["due_date"], blk["release_time"] + blk["processing_time"])
        t = (core_lo + core_hi) // 2 if core_lo < core_hi else blk["release_time"]
        present = [bid for bid, a in asg.items()
                   if bid != b and a["bay_id"] == j
                   and a["entry_time"] <= t < a["exit_time"]]
        group = sorted(present + [b], key=lambda i: -poly_area(
            prob["blocks"][i]["shape"][0]["layers"][0]))
        pl = _pack_with_positions(group, prob, W, H)
        if pl is None:
            pl = _pack_with_positions([b] + [i for i in group if i != b], prob, W, H)
        if pl is None:
            continue
        n_static += 1
        sol2 = _dropin_solution(prob, asg, pl, b, core_lo)
        with contextlib.redirect_stdout(io.StringIO()):
            r2 = check_feasibility(prob, sol2)
        if r2["feasible"] and r2["objective"] < base_obj - 1e-6:
            n_conv += 1
            best_delta = max(best_delta, base_obj - r2["objective"])
        elif not r2["feasible"]:
            fail_stages.append(r2["stage"])
    return {"instance": name, "Z1": r["obj1"], "probed": len(tardy),
            "static_ok": n_static, "converted": n_conv, "best_obj_delta": best_delta,
            "fail_stages": fail_stages}


if __name__ == "__main__":
    names = sys.argv[1:] or ["prob_38", "prob_27", "prob_31", "prob_40", "prob_21"]
    tot_p = tot_s = tot_c = 0
    for nm in names:
        res = convert_instance(nm)
        if res is None:
            print(f"{nm}: no incumbent", flush=True)
            continue
        tot_p += res["probed"]; tot_s += res["static_ok"]; tot_c += res["converted"]
        from collections import Counter
        print(f"{res['instance']:9s} Z1={res['Z1']:.0f} probed={res['probed']} "
              f"static={res['static_ok']} CONVERTED={res['converted']} "
              f"best_obj_delta={res['best_obj_delta']:.0f} "
              f"fail_stages={dict(Counter(res['fail_stages']))}", flush=True)
    print(f"\nTOTAL: static {tot_s}/{tot_p}; FULL-FEASIBLE CONVERSIONS {tot_c}/{tot_p} "
          f"(each conversion = a strictly-better solution the converged engine missed)")
