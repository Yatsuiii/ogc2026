"""Does a FAST feasible construction beat the slow organizer baseline at tight budgets?

The engine is the powerhouse (trivial base -> engine reached Z1=6253 on prob_38), but the
organizer baseline's O(P^3) placement OVERRUNS on dense instances and starves the engine
(prob_38 @180s: baseline 154s, engine 15s -> Z1=31435). Hypothesis: skipping the baseline
and letting the engine optimize a trivial-feasible base from t=0 gives it far more time and
a better result whenever the baseline would overrun. This would lift ALL dense instances
(not just by CP-SAT's ~0.4%).

A/B per budget: 'current' = full M.algorithm; 'trivial_engine' = trivial base ->
_reinsertion_engine for the whole budget. Lower obj wins. Env: INST (38), DIR (instances2),
BUDGETS (comma list, default "90,180").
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

import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BUDGETS = [float(b) for b in os.environ.get("BUDGETS", "90,180").split(",")]


def _current(prob, budget):
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, budget)
        r = utils.check_feasibility(prob, sol)
    return r


def _trivial_engine(prob, budget):
    bd = prob["blocks"]
    w = prob["weights"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    t = time.monotonic()
    with redirect_stdout(StringIO()):
        triv = M._trivial_feasible(prob)
        r0 = utils.check_feasibility(prob, triv)
        a, bp, bs, bl = M._parse_solution(prob, triv)
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], t + budget - 2.0)
        r = utils.check_feasibility(prob, sol)
    return r


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    nb, nbay = len(prob["blocks"]), len(prob["bays"])
    print(f"=== construction A/B: prob_{INST} (b{nb}/{nbay}) ===")
    for budget in BUDGETS:
        cur = _current(prob, budget)
        tre = _trivial_engine(prob, budget)
        if not cur["feasible"] or not tre["feasible"]:
            print(f"  @{budget:.0f}s: FEASIBILITY cur={cur['feasible']} triv_eng={tre['feasible']}")
            continue
        d = cur["objective"] - tre["objective"]
        verdict = "TRIVIAL+ENGINE WINS" if d > 1e-6 else ("tie" if abs(d) <= 1e-6 else "current wins")
        print(f"  @{budget:.0f}s: {verdict}  current obj={cur['objective']:.0f} (Z1={cur['obj1']:.0f}) | "
              f"triv+eng obj={tre['objective']:.0f} (Z1={tre['obj1']:.0f})")


if __name__ == "__main__":
    main()
