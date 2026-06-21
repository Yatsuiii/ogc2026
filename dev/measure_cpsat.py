"""Measure CP-SAT's TRUE marginal value on a well-optimized (server-quality) base.

The full pipeline can't be run locally on dense instances because the organizer baseline
overruns this laptop (154s of 180s), starving the engine -> the base stays poorly
optimized -> CP-SAT shows an inflated gain (it's just finishing the engine's job). To get
the server-relevant number we bypass the slow baseline: build an instant trivial-feasible
base, give the ENGINE the full wall-clock to optimize it, then run CP-SAT on that
well-optimized base and report the MARGINAL gain.

Reports: trivial base obj, engine-optimized obj/Z1 (the server-quality base), and CP-SAT's
marginal delta on top. Env: INST (38), DIR (instances2), ENGINE_T (300), REPAIR_T (60),
WIN (15), CPSAT_T (20).
"""
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import cpsat_repair  # noqa: E402
import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
ENGINE_T = float(os.environ.get("ENGINE_T", "300"))
REPAIR_T = float(os.environ.get("REPAIR_T", "60"))
WIN = int(os.environ.get("WIN", "15"))
CPSAT_T = float(os.environ.get("CPSAT_T", "20"))


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    bd = prob["blocks"]
    w1 = prob["weights"]["w1"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])

    # 1. instant feasible base (no slow baseline)
    triv = M._trivial_feasible(prob)
    r0 = utils.check_feasibility(prob, triv)
    print(f"prob_{INST}: trivial base feasible={r0['feasible']} obj={r0['objective']:.0f} Z1={r0['obj1']:.0f}")

    # 2. engine optimizes the base for the full wall-clock -> server-quality base
    assigns, bp, bs, bl = M._parse_solution(prob, triv)
    t = time.monotonic()
    with redirect_stdout(StringIO()):
        eng_sol, _ = M._reinsertion_engine(prob, bays, bd, bay_weights,
                                            w1, prob["weights"]["w2"], prob["weights"]["w3"],
                                            assigns, bp, bs, bl, r0["objective"], t + ENGINE_T)
        re = utils.check_feasibility(prob, eng_sol)
    print(f"  engine-optimized ({ENGINE_T:.0f}s): feasible={re['feasible']} obj={re['objective']:.0f} "
          f"Z1={re['obj1']:.0f} Z2={re['obj2']:.0f} Z3={re['obj3']:.0f}")

    # 3. CP-SAT marginal gain on the well-optimized base
    eng_assigns, _, _, _ = M._parse_solution(prob, eng_sol)
    t = time.monotonic()
    n = cpsat_repair.repair(prob, eng_assigns, t + REPAIR_T, win=WIN, cands=6, cpsat_t=CPSAT_T)
    cp_sol = {"operations": M._build_operations(eng_assigns)}
    rc = utils.check_feasibility(prob, cp_sol)
    if not rc["feasible"]:
        print(f"  CP-SAT: INFEASIBLE decode (bug) stage={rc.get('stage')}")
        return
    dz1 = re["obj1"] - rc["obj1"]
    pct = 100.0 * dz1 / re["obj1"] if re["obj1"] > 0 else 0.0
    print(f"  CP-SAT marginal ({n} repairs): Z1 {re['obj1']:.0f} -> {rc['obj1']:.0f} "
          f"(-{pct:.1f}%)  obj {re['objective']:.0f} -> {rc['objective']:.0f}  feasible=True")
    print(f"  >>> TRUE marginal CP-SAT value on a well-optimized base: -{pct:.1f}% Z1")


if __name__ == "__main__":
    main()
