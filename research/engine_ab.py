"""
Does a better CONSTRUCTION lead the reinsertion ENGINE to a lower final Z1?

Feeds two constructions (EDD-free vs release-free, both from research/pack.py)
into archive/submissions/submission_v26's _reinsertion_engine for a FIXED outer-iteration budget
(OGC_MAX_OUTER => byte-deterministic, so CPU contention can't corrupt the A/B),
and compares the engine-final objective / Z1.
"""
import contextlib
import io
import os
import sys
import time

os.environ.setdefault("OGC_MAX_OUTER", "6")   # deterministic engine budget
os.environ.setdefault("OGC_MAX_RESTARTS", "0")
os.environ.setdefault("PYTHONHASHSEED", "0")

from ogc_lib import ROOT, load  # noqa: E402

SUB_DIR = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB_DIR not in sys.path:
    sys.path.insert(0, SUB_DIR)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402
import pack, strategies as S  # noqa: E402


def run_engine(prob, sol, budget):
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    r0 = check_feasibility(prob, sol)
    assignments, bp, bs, bl = M._parse_solution(prob, sol)
    deadline = time.monotonic() + budget
    with contextlib.redirect_stdout(io.StringIO()):
        cand_sol, cand_obj = M._reinsertion_engine(
            prob, bays, prob["blocks"], bw, w1, w2, w3,
            assignments, bp, bs, bl, r0["objective"], deadline)
    rc = check_feasibility(prob, cand_sol)
    return r0, rc


def main():
    names = sys.argv[1:] or ["prob_21", "prob_27", "prob_31", "prob_38", "prob_40",
                             "prob_13", "prob_5", "prob_9"]
    budget = float(os.environ.get("AB_BUDGET", "25"))
    print(f"OGC_MAX_OUTER={os.environ['OGC_MAX_OUTER']} budget={budget}s")
    print(f"{'inst':9s} | {'EDD con Z1':>11s} {'EDD eng Z1':>11s} | "
          f"{'rel con Z1':>11s} {'rel eng Z1':>11s} | {'eng winner':>10s}")
    for name in names:
        prob = load(name)
        pack.set_slot_mode("asap")
        sol_e, _ = pack.pack(prob, S.order_edd(prob), assign=None)
        sol_r, _ = pack.pack(prob, S.order_release(prob), assign=None)
        ce, ee = run_engine(prob, sol_e, budget)
        cr, er = run_engine(prob, sol_r, budget)
        z1_ee = ee["obj1"] if ee["feasible"] else None
        z1_er = er["obj1"] if er["feasible"] else None
        win = "release" if (z1_er is not None and z1_ee is not None and z1_er < z1_ee) else (
              "edd" if (z1_er is not None and z1_ee is not None and z1_ee < z1_er) else "tie/na")
        print(f"{name:9s} | {ce['obj1']:>11.0f} {(z1_ee if z1_ee is not None else -1):>11.0f} | "
              f"{cr['obj1']:>11.0f} {(z1_er if z1_er is not None else -1):>11.0f} | {win:>10s}",
              flush=True)


if __name__ == "__main__":
    main()
