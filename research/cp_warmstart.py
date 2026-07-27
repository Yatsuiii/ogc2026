"""
DECISIVE tier-2 test: per-bay exact re-optimization warm-started from the CONVERGED
ENGINE solution. Monotone by warm-start (solver starts at the engine incumbent, keeps
its best -> never worse). If CP beats the converged engine, exact per-bay optimization
is a real, monotone Z1 lever the local search cannot reach.
"""
import contextlib
import io
import os
import sys
import time

from ogc_lib import ROOT, load
from cp_bay import solve_bay

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M
from utils import Block, check_feasibility  # noqa: E402


def converged_engine(prob, budget):
    """Full pipeline solution (converged)."""
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, budget)
    r = check_feasibility(prob, sol)
    return sol, r


def per_bay_from_sol(prob, sol):
    """{bay: [bids]}, {bid: (entry, bx0, by0, w, h)}, {bay: engine_tard}."""
    ent, ext, bayof, oi = {}, {}, {}, {}
    for t_str, ops in sol["operations"].items():
        t = int(t_str)
        for op in ops:
            if op["type"] == "ENTRY":
                ent[op["block_id"]] = t; bayof[op["block_id"]] = op["bay_id"]
                oi[op["block_id"]] = (op["x"], op["y"], op["orient_idx"])
            else:
                ext[op["block_id"]] = t
    by_bay, hints, etard = {}, {}, {}
    for bid in ent:
        j = bayof[bid]
        by_bay.setdefault(j, []).append(bid)
        x, y, o = oi[bid]
        blk = Block(block_id=bid, block_data=prob["blocks"][bid], x=int(x), y=int(y), orient_idx=o)
        bx0, by0, bx1, by1 = blk.bounding_rect()
        hints[bid] = (ent[bid], int(round(bx0)), int(round(by0)),
                      int(round(bx1 - bx0)), int(round(by1 - by0)))
        etard[j] = etard.get(j, 0) + max(0, ext[bid] - prob["blocks"][bid]["due_date"])
    return by_bay, hints, etard


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_38"
    eng_budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60
    cp_tl = float(sys.argv[3]) if len(sys.argv) > 3 else 60
    prob = load(name)
    t0 = time.time()
    sol, r = converged_engine(prob, eng_budget)
    print(f"{name}: CONVERGED engine Z1={r['obj1']:.0f} (feasible={r['feasible']}, {time.time()-t0:.0f}s)")
    by_bay, hints, etard = per_bay_from_sol(prob, sol)
    tot_e = tot_c = 0
    for j in sorted(by_bay):
        blocks = by_bay[j]
        e = etard.get(j, 0)
        res = solve_bay(prob, j, blocks, time_limit=cp_tl,
                        hints={b: hints[b] for b in blocks})
        c = res["tard"] if res and res["tard"] is not None else None
        tot_e += e
        tot_c += c if c is not None else e   # if CP failed, keep engine (monotone)
        d = f"{(c-e)/e*100:+.0f}%" if (c is not None and e) else ""
        print(f"  bay {j}: n={len(blocks):3d}  engine={e:6.0f}  CP={c}  {d}  [{res['status'] if res else 'None'}]")
    print(f"TOTAL Z1 (same assignment): engine={tot_e:.0f}  CP-warmstart={tot_c}  "
          f"=> {(tot_c-tot_e)/tot_e*100:+.1f}% vs converged engine")


if __name__ == "__main__":
    main()
