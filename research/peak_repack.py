"""
Decisive probe for the GEOMETRY axis: joint peak-window re-pack.

The single-block probe (ontime_probe.py) froze all neighbors and found 0/198
tardy blocks placeable on-time -- but frozen neighbors can block the nested
arrangement a JOINT re-pack could reach. This probe asks the joint question:

  For a tardy block b (bay j, a time t inside its zero-tardiness core), take the
  blocks co-present in j at t under the incumbent schedule, and re-pack them ALL
  TOGETHER with b, exact polygon geometry, full integer grid, all orientations.
  Does a feasible simultaneous packing exist?

Static same-layer non-overlap only (Stage-4); crane sweep is deliberately
ignored, so this is an OPTIMISTIC upper bound on geometric headroom:
  - failures here close the geometry axis hard (even ignoring the crane,
    the peak is spatially saturated);
  - successes prove headroom exists and justify NFP/joint-repack work
    (subject to a crane-feasibility follow-up).
Greedy packer (largest-first bottom-left, retry with b first), so individual
failures are evidence-not-proof; successes are proof.
"""
import contextlib
import io
import os
import sys

from ogc_lib import ROOT, load, poly_area

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402  (compiled overlap via M._xover)
import pack  # noqa: E402
import strategies as S  # noqa: E402

GRID = 1


def _layers_at(blk_data, oi, x, y):
    """World-coordinate layer vertex lists for placement (x, y, oi), anchored the
    same way utils.Block does it (reference point = first vertex of first layer)."""
    layers = [l for l in blk_data["shape"][oi]["layers"] if l]
    if not layers:
        return []
    rx, ry = layers[0][0]
    return [[[vx + x - rx, vy + y - ry] for vx, vy in l] for l in layers]


def _bbox(verts):
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    return min(xs), min(ys), max(xs), max(ys)


def _fits_bay(layers, W, H):
    for l in layers:
        x0, y0, x1, y1 = _bbox(l)
        if x0 < -1e-6 or y0 < -1e-6 or x1 > W + 1e-6 or y1 > H + 1e-6:
            return False
    return True


def _conflicts(layers, placed_layers):
    """Static same-layer overlap vs every placed block (Stage-4 rule)."""
    for pl in placed_layers:
        for k in range(min(len(layers), len(pl))):
            if M._xover(layers[k], pl[k]):
                return True
    return False


def _place_one(blk, placed, W, H):
    """Bottom-left exact-geometry placement of one block against `placed` layer
    sets. Returns the block's world layers on success, None if no position fits."""
    import math
    for oi in range(len(blk["shape"])):
        base = _layers_at(blk, oi, 0, 0)
        if not base:
            continue
        bx0, by0, bx1, by1 = _bbox([v for l in base for v in l])
        w, h = bx1 - bx0, by1 - by0
        if w > W + 1e-6 or h > H + 1e-6:
            continue
        # scan anchor positions bottom-left; offset so the bbox starts at (px, py)
        for py in range(0, int(H - h) + 1, GRID):
            for px in range(0, int(W - w) + 1, GRID):
                layers = _layers_at(blk, oi, math.ceil(px - bx0), math.ceil(py - by0))
                if _fits_bay(layers, W, H) and not _conflicts(layers, placed):
                    return layers
    return None


def _try_pack(blk_ids, prob, W, H):
    """Greedy exact-geometry bottom-left packing of blk_ids (in given order) into
    an empty W x H bay. Returns True if ALL fit simultaneously."""
    placed = []
    for bid in blk_ids:
        layers = _place_one(prob["blocks"][bid], placed, W, H)
        if layers is None:
            return False
        placed.append(layers)
    return True


def _engine_incumbent(prob, budget):
    """Engine-converged incumbent: pack (EDD/free) then _reinsertion_engine.
    Returns (assignments, feasibility_result) or None."""
    import time
    from utils import Bay, check_feasibility
    pack.set_slot_mode("asap")
    sol, _ = pack.pack(prob, S.order_edd(prob), assign=None)
    r0 = check_feasibility(prob, sol)
    if not r0["feasible"]:
        return None
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
    a, bp, bs, bl = M._parse_solution(prob, sol)
    with contextlib.redirect_stdout(io.StringIO()):
        cand, _ = M._reinsertion_engine(prob, bays, prob["blocks"], bw, w1, w2, w3,
                                        a, bp, bs, bl, r0["objective"],
                                        time.monotonic() + budget)
    rc = check_feasibility(prob, cand)
    if not rc["feasible"]:
        return None
    asg_raw, _, _, _ = M._parse_solution(prob, cand)
    # normalize to pack-style keys (entry_time/exit_time)
    asg = {bid: {"block_id": bid, "bay_id": a["bay_id"], "x": a["x"], "y": a["y"],
                 "orient_idx": a["orient_idx"],
                 "entry_time": a["entry"], "exit_time": a["exit"]}
           for bid, a in asg_raw.items()}
    return asg, rc


ENGINE_BUDGET = float(os.environ.get("PEAK_ENGINE_BUDGET", "0"))


def probe_instance(name, max_tardy=10):
    prob = load(name)
    if ENGINE_BUDGET > 0:
        out = _engine_incumbent(prob, ENGINE_BUDGET)
        if out is None:
            return None
        asg, r = out
    else:
        pack.set_slot_mode("asap")
        sol, asg = pack.pack(prob, S.order_edd(prob), assign=None)
        r = pack.evaluate(prob, sol)
        if not r["feasible"]:
            return None
    tardy = sorted(
        (bid for bid, a in asg.items()
         if a["exit_time"] > prob["blocks"][bid]["due_date"]),
        key=lambda b: -(asg[b]["exit_time"] - prob["blocks"][b]["due_date"]))[:max_tardy]
    n_ok = 0
    results = []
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
        group = present + [b]
        order1 = sorted(group, key=lambda i: -poly_area(
            prob["blocks"][i]["shape"][0]["layers"][0]))
        ok = _try_pack(order1, prob, W, H)
        if not ok:
            ok = _try_pack([b] + [i for i in order1 if i != b], prob, W, H)
        n_ok += ok
        results.append((b, len(present), ok))
    return {"instance": name, "Z1": r["obj1"], "probed": len(tardy),
            "joint_packable": n_ok, "detail": results}


if __name__ == "__main__":
    names = sys.argv[1:] or ["prob_38", "prob_27", "prob_31", "prob_40", "prob_21"]
    tot_p = tot_ok = 0
    for nm in names:
        res = probe_instance(nm)
        if res is None:
            print(f"{nm}: infeasible incumbent", flush=True)
            continue
        tot_p += res["probed"]
        tot_ok += res["joint_packable"]
        print(f"{res['instance']:9s} Z1={res['Z1']:.0f} probed={res['probed']} "
              f"joint-packable-with-tardy-block={res['joint_packable']} "
              f"detail={[(b, n, 'OK' if ok else 'no') for b, n, ok in res['detail']]}",
              flush=True)
    print(f"\nTOTAL: {tot_ok}/{tot_p} peak windows admit a joint exact re-pack "
          f"including the tardy block (crane ignored = optimistic bound)")
