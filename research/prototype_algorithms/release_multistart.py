"""
PROTOTYPE (recommendation #1): diverse-ordering keep-best multistart.

The reinsertion engine equalizes construction quality, but leaves a small,
instance-dependent residual (research/engine_ab.py). `release` ordering wins that
residual on dense instances while EDD wins on a few Family-A instances. So we
seed the engine from BOTH (plus `density`) and keep the best feasible result --
monotone by construction (can only help), and it captures the wins of each seed.

This is the construction-side move that the shipped restart pool never makes (it
varies shakes/assignment, never the construction ORDER). Different from v22's
diverse SHAKE (which lost): this re-seeds from a different construction, not a
perturbation of the converged solution.

Run:  python release_multistart.py prob_21 prob_38 ...
"""
import contextlib
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.dirname(HERE)
if RES not in sys.path:
    sys.path.insert(0, RES)

from ogc_lib import ROOT, load  # noqa: E402

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402
import pack  # noqa: E402
import strategies as S  # noqa: E402

SEED_ORDERS = {"edd": S.order_edd, "release": S.order_release, "density": S.order_density}


def engine_from(prob, sol, budget):
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
    r0 = check_feasibility(prob, sol)
    a, bp, bs, bl = M._parse_solution(prob, sol)
    with contextlib.redirect_stdout(io.StringIO()):
        cand, _ = M._reinsertion_engine(prob, bays, prob["blocks"], bw, w1, w2, w3,
                                        a, bp, bs, bl, r0["objective"],
                                        time.monotonic() + budget)
    return check_feasibility(prob, cand)


def solve(prob, budget_per_seed=30):
    pack.set_slot_mode("asap")
    best = None
    for name, ofn in SEED_ORDERS.items():
        sol, _ = pack.pack(prob, ofn(prob), assign=None)
        r = engine_from(prob, sol, budget_per_seed)
        if r["feasible"] and (best is None or r["objective"] < best[1]):
            best = (name, r["objective"], r["obj1"])
    return best


if __name__ == "__main__":
    os.environ.setdefault("OGC_MAX_OUTER", "4")
    names = sys.argv[1:] or ["prob_21", "prob_31", "prob_38"]
    for nm in names:
        b = solve(load(nm))
        print(f"{nm}: best seed={b[0]} obj={b[1]:.0f} Z1={b[2]:.0f}", flush=True)
