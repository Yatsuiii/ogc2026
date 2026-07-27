"""
Benchmark the true-tardiness assignment THROUGH the engine vs free-search and the
(losing) area-surrogate masters. Does a tardiness-estimate objective beat the
area proxies and free-search?
"""
import contextlib
import io
import os
import sys
import time

os.environ.setdefault("OGC_MAX_OUTER", "3")
os.environ.setdefault("OGC_MAX_RESTARTS", "0")
os.environ.setdefault("PYTHONHASHSEED", "0")

from ogc_lib import ROOT, load  # noqa: E402

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402
import pack  # noqa: E402
import strategies as S  # noqa: E402


def engine_final(prob, sol, budget):
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
    r0 = check_feasibility(prob, sol)
    if not r0["feasible"]:
        return None
    a, bp, bs, bl = M._parse_solution(prob, sol)
    with contextlib.redirect_stdout(io.StringIO()):
        cand, _ = M._reinsertion_engine(prob, bays, prob["blocks"], bw, w1, w2, w3,
                                        a, bp, bs, bl, r0["objective"],
                                        time.monotonic() + budget)
    rc = check_feasibility(prob, cand)
    return rc["obj1"] if rc["feasible"] else None


def main():
    budget = float(os.environ.get("AB_BUDGET", "18"))
    names = sys.argv[1:] or ["prob_31", "prob_38", "prob_40", "prob_27", "prob_9", "prob_21"]
    print(f"{'inst':9s} | {'free':>8s} {'true_tard':>10s} {'sched_first':>12s} | best vs free")
    for name in names:
        prob = load(name)
        pack.set_slot_mode("asap")
        free_sol, _ = pack.pack(prob, S.order_edd(prob), assign=None)
        tt_sol, _ = pack.pack(prob, S.order_edd(prob), assign=S.assign_true_tardiness(prob))
        # combine the two best levers: schedule_first order + true_tardiness assignment
        sf_tt_sol, _ = pack.pack(prob, S.order_schedule_first(prob), assign=S.assign_true_tardiness(prob))
        free = engine_final(prob, free_sol, budget)
        tt = engine_final(prob, tt_sol, budget)
        sftt = engine_final(prob, sf_tt_sol, budget)
        vals = {"free": free, "true_tard": tt, "sf+tt": sftt}
        v = {k: x for k, x in vals.items() if x is not None}
        best = min(v, key=v.get)
        d = (v[best] - free) / free * 100 if (free and free > 0) else 0
        print(f"{name:9s} | {free:>8.0f} {tt:>10.0f} {sftt:>12.0f} | {best} ({d:+.1f}%)", flush=True)


if __name__ == "__main__":
    main()
