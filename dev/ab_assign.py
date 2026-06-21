"""Does the initial BAY ASSIGNMENT change the engine's final result, or does the engine
converge regardless? This is the make-or-break test for the 'better bay assignment' lever:
if the engine reaches the same Z1 from any assignment, the lever is dead.

We build two feasible bases that differ ONLY in bay assignment, then give each the same
engine wall-clock and compare final Z1:
  A) trivial      -- M._trivial_feasible (first-fitting bay; in practice dumps most blocks
                     into bay 0), global-sequential schedule.
  B) balanced     -- same global-sequential construction, but each block (release order) is
                     forced into the least area*workload-loaded bay so far.
Both use the SAME sequential placement (one block ever present -> all five feasibility stages
pass trivially), so the ONLY difference is which bay each block sits in. Both are deliberately
POOR schedules; the engine optimizes from there. If B's engine result beats A's by a real
margin, the engine CANNOT self-correct a bad assignment -> a contention-aware assignment is a
genuine lever. If they converge, the lever is dead.

This probe is LOCALLY VALID: it hands the engine a pre-built base (no baseline overrun, no
Gurobi), so it isolates exactly one question -- engine convergence vs initial assignment.
Env: INST (38), DIR (instances2), ENGINE_T (120).
"""
import json
import math
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

from shapely.geometry import Polygon

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
ENGINE_T = float(os.environ.get("ENGINE_T", "120"))


def _area(blk):
    return Polygon(blk["shape"][0]["layers"][0]).area


def _seq_base(prob, bay_of):
    """Global-sequential feasible base (mirrors M._trivial_feasible's placement exactly) but
    forces each block into bay_of[bid] when it fits there, else the first bay that fits.
    Sequential non-overlapping windows -> at most one block present -> feasible by stage 5.
    Differs from a plain trivial base ONLY in bay assignment."""
    bd_all = prob["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    assignments = {}
    cursor = 0
    order = sorted(range(len(bd_all)), key=lambda i: bd_all[i]["release_time"])
    for bid in order:
        bd = bd_all[bid]
        bay_order = [bay_of[bid]] + [j for j in range(len(bays)) if j != bay_of[bid]]
        placed = None
        for j in bay_order:
            bay = bays[j]
            for oi in range(len(bd["shape"])):
                lx, ly, hx, hy = M.bg._block_bbox(bd, oi)
                x = math.ceil(-lx - 1e-9)
                y = math.ceil(-ly - 1e-9)
                if x + hx <= bay.width + 1e-9 and y + hy <= bay.height + 1e-9:
                    placed = (j, oi, int(x), int(y))
                    break
            if placed:
                break
        if placed is None:
            placed = (bay_of[bid], 0, 0, 0)
        j, oi, x, y = placed
        entry = max(int(bd["release_time"]), cursor)
        exit_t = entry + max(int(bd["processing_time"]), 1)
        cursor = exit_t
        assignments[bid] = {"block_id": bid, "bay_id": j, "x": x, "y": y,
                            "orient_idx": oi, "entry": entry, "exit": exit_t}
    return {"operations": M._build_operations(assignments)}


def _balanced_bay_of(prob):
    bd = prob["blocks"]
    n_bays = len(prob["bays"])
    load = [0.0] * n_bays
    bay_of = {}
    for bid in sorted(range(len(bd)), key=lambda i: bd[i]["release_time"]):
        j = min(range(n_bays), key=lambda b: load[b])
        bay_of[bid] = j
        load[j] += _area(bd[bid]) * bd[bid]["workload"]
    return bay_of


def _engine_from(prob, base_sol, budget):
    bd = prob["blocks"]
    w = prob["weights"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    t = time.monotonic()
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, base_sol)
        if not r0["feasible"]:
            return {"feasible": False, "base_stage": r0.get("stage")}
        a, bp, bs, bl = M._parse_solution(prob, base_sol)
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], t + budget - 1.0)
        return utils.check_feasibility(prob, sol)


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    n_bays = len(prob["bays"])
    print(f"=== assignment A/B: prob_{INST} ({len(prob['blocks'])} blocks, {n_bays} bays) "
          f"engine_t={ENGINE_T:.0f}s ===")

    triv = M._trivial_feasible(prob)
    bal = _seq_base(prob, _balanced_bay_of(prob))

    # Harness sanity: both bases MUST be feasible before we trust the comparison.
    with redirect_stdout(StringIO()):
        ft = utils.check_feasibility(prob, triv)
        fb = utils.check_feasibility(prob, bal)
    if not ft["feasible"] or not fb["feasible"]:
        print(f"  BASE INFEASIBLE: trivial={ft['feasible']}(stage {ft.get('stage')}) "
              f"balanced={fb['feasible']}(stage {fb.get('stage')}) -- harness still broken")
        return
    print(f"  bases feasible. base Z1: trivial={ft['obj1']:.0f} balanced={fb['obj1']:.0f}")

    rt = _engine_from(prob, triv, ENGINE_T)
    rb = _engine_from(prob, bal, ENGINE_T)
    print(f"  engine-from-TRIVIAL  : Z1={rt['obj1']:.0f} obj={rt['objective']:.0f}")
    print(f"  engine-from-BALANCED : Z1={rb['obj1']:.0f} obj={rb['objective']:.0f}")
    d = rt["obj1"] - rb["obj1"]
    pct = 100.0 * d / rt["obj1"] if rt["obj1"] > 0 else 0.0
    verdict = ("ASSIGNMENT MATTERS (balanced better)" if d > 1e-6 else
               "assignment irrelevant (engine converges)" if abs(d) < 1e-6 else
               "trivial better (balanced heuristic poor)")
    print(f"  >>> {verdict}  delta_Z1={d:+.0f} ({pct:+.1f}%)")


if __name__ == "__main__":
    main()
