"""
TIER-2 PROBE: monolithic per-bay CP-SAT scheduling+packing model vs the engine.

For a fixed set of blocks assigned to one bay, minimize total tardiness exactly
(within a time limit) with:
  - entry_i in [release_i, horizon], exit_i = entry_i + proc_i
  - orientation choice (2 distinct bboxes) -> (w_i, h_i)
  - x_i,y_i placement in the bay
  - pairwise NO space-time overlap: time-sep OR x-sep OR y-sep (a 3D diffn).
    Non-overlapping (x,y) footprints => crane path always clear, so this single
    constraint also encodes crane feasibility (nesting, the only thing bbox-overlap
    over-forbids, is crane-unreachable -- see research report 8d). Near-exact model.
  - minimize sum tardiness.

Compares CP's bay tardiness to what the ENGINE (research/pack.py free search) leaves
on the SAME block set. CP << engine on small bays => exact optimization is the tier-2 path.
"""
import sys

import numpy as np
from ortools.sat.python import cp_model

from ogc_lib import load
import pack
import strategies as S


def _distinct_bboxes(blk):
    seen = {}
    for o in blk["shape"]:
        vs = [v for l in o["layers"] if l for v in l]
        xs = [v[0] for v in vs]; ys = [v[1] for v in vs]
        w = int(np.ceil(max(xs) - min(xs))); h = int(np.ceil(max(ys) - min(ys)))
        seen[(w, h)] = None
    return list(seen.keys())


def solve_bay(prob, bay_id, block_ids, time_limit=30, horizon=None, hints=None):
    """hints: {bid: (entry, bx0, by0, w, h)} from an incumbent (e.g. the engine).
    Added as CP-SAT solution hints so the solver starts from that incumbent and can
    only improve -> the per-bay re-optimization is MONOTONE vs the engine."""
    W = prob["bays"][bay_id]["width"]
    H = prob["bays"][bay_id]["height"]
    bd = prob["blocks"]
    if horizon is None:
        horizon = max(bd[i]["due_date"] for i in block_ids) + max(bd[i]["processing_time"] for i in block_ids) + 1
    m = cp_model.CpModel()
    ent, w, h, x, y, tard = {}, {}, {}, {}, {}, {}
    for i in block_ids:
        b = bd[i]
        r, p, d = b["release_time"], b["processing_time"], b["due_date"]
        ent[i] = m.NewIntVar(r, horizon - p, f"ent{i}")
        boxes = [bb for bb in _distinct_bboxes(b) if bb[0] <= W and bb[1] <= H]
        if not boxes:
            return None  # a block doesn't fit this bay
        if len(boxes) == 1:
            w[i] = m.NewConstant(boxes[0][0]); h[i] = m.NewConstant(boxes[0][1])
        else:
            sel = m.NewIntVar(0, len(boxes) - 1, f"or{i}")
            w[i] = m.NewIntVar(min(b[0] for b in boxes), max(b[0] for b in boxes), f"w{i}")
            h[i] = m.NewIntVar(min(b[1] for b in boxes), max(b[1] for b in boxes), f"h{i}")
            m.AddElement(sel, [b[0] for b in boxes], w[i])
            m.AddElement(sel, [b[1] for b in boxes], h[i])
        x[i] = m.NewIntVar(0, W, f"x{i}"); y[i] = m.NewIntVar(0, H, f"y{i}")
        m.Add(x[i] + w[i] <= W); m.Add(y[i] + h[i] <= H)
        tard[i] = m.NewIntVar(0, horizon, f"t{i}")
        m.Add(tard[i] >= ent[i] + p - d)
        if hints and i in hints:
            he, hx, hy, hw, hh = hints[i]
            m.AddHint(ent[i], int(max(r, min(horizon - p, he))))
            m.AddHint(x[i], int(max(0, min(W, hx))))
            m.AddHint(y[i], int(max(0, min(H, hy))))

    ids = list(block_ids)
    for a in range(len(ids)):
        for c in range(a + 1, len(ids)):
            i, k = ids[a], ids[c]
            pi, pk = bd[i]["processing_time"], bd[k]["processing_time"]
            t1 = m.NewBoolVar(""); t2 = m.NewBoolVar("")
            lx = m.NewBoolVar(""); rx = m.NewBoolVar("")
            ly = m.NewBoolVar(""); ry = m.NewBoolVar("")
            m.Add(ent[i] + pi <= ent[k]).OnlyEnforceIf(t1)
            m.Add(ent[k] + pk <= ent[i]).OnlyEnforceIf(t2)
            m.Add(x[i] + w[i] <= x[k]).OnlyEnforceIf(lx)
            m.Add(x[k] + w[k] <= x[i]).OnlyEnforceIf(rx)
            m.Add(y[i] + h[i] <= y[k]).OnlyEnforceIf(ly)
            m.Add(y[k] + h[k] <= y[i]).OnlyEnforceIf(ry)
            m.AddBoolOr([t1, t2, lx, rx, ly, ry])

    m.Minimize(sum(tard.values()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_search_workers = 8
    st = solver.Solve(m)
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"tard": sum(int(solver.Value(tard[i])) for i in block_ids),
                "status": solver.StatusName(st), "n": len(block_ids),
                "bound": solver.BestObjectiveBound()}
    return {"tard": None, "status": solver.StatusName(st), "n": len(block_ids)}


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_2"
    tl = float(sys.argv[2]) if len(sys.argv) > 2 else 25
    prob = load(name)
    # engine (free-search) solution -> assignment + per-block tardiness
    pack.set_slot_mode("asap")
    sol, asg = pack.pack(prob, S.order_edd(prob), assign=None)
    r = pack.evaluate(prob, sol)
    print(f"{name}: engine(pack) total Z1={r['obj1']:.0f} feasible={r['feasible']}")
    by_bay = {}
    eng_tard = {}
    for bid, a in asg.items():
        by_bay.setdefault(a["bay_id"], []).append(bid)
        eng_tard[a["bay_id"]] = eng_tard.get(a["bay_id"], 0) + max(0, a["exit_time"] - prob["blocks"][bid]["due_date"])
    tot_eng = tot_cp = 0
    for j in sorted(by_bay):
        blocks = by_bay[j]
        res = solve_bay(prob, j, blocks, time_limit=tl)
        e = eng_tard.get(j, 0)
        tot_eng += e
        cp = res["tard"] if res and res["tard"] is not None else None
        if cp is not None:
            tot_cp += cp
        print(f"  bay {j}: n={len(blocks):3d}  engine_tard={e:6.0f}  CP_tard={cp}  "
              f"[{res['status'] if res else 'None'}]")
    print(f"TOTAL over bays with same assignment: engine={tot_eng:.0f}  CP={tot_cp}  "
          f"(CP/engine = {tot_cp/tot_eng if tot_eng else 0:.2f})")


if __name__ == "__main__":
    main()
