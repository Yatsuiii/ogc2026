"""
Does the engine converge ALL starts to one basin, or do different bay-ASSIGNMENT
partitions (the real basin selector) reach genuinely different finals?

This is the decisive test of "is the engine a true attractor" AND benchmarks the
three assignment master problems (min-max congestion / area-overflow / interval
coloring) THROUGH the engine. Each start is packed (EDD order, fixed assignment)
then run to engine convergence (OGC_MAX_OUTER, deterministic). We report the
spread of engine-final Z1 and whether any assignment beats the free-search start.

If finals collapse to ~one value  -> engine is a strong attractor (need new engine).
If finals spread and some beat free -> assignment IS the basin lever (build it).
"""
import contextlib
import io
import os
import sys
import time

os.environ.setdefault("OGC_MAX_OUTER", "8")     # converge the engine, deterministic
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


def starts(prob):
    """name -> (sol). free = EDD/free-search (reference); rest = fixed assignment."""
    out = {}
    pack.set_slot_mode("asap")
    out["free"], _ = pack.pack(prob, S.order_edd(prob), assign=None)
    for name, fn in S.MASTERS.items():
        out[name], _ = pack.pack(prob, S.order_edd(prob), assign=fn(prob))
    return out


def main():
    names = sys.argv[1:] or ["prob_21", "prob_27", "prob_31", "prob_38", "prob_40", "prob_9"]
    budget = float(os.environ.get("AB_BUDGET", "40"))
    order = ["free", "minmax_congestion", "area_overflow", "interval_coloring", "random", "pref"]
    print(f"OGC_MAX_OUTER={os.environ['OGC_MAX_OUTER']} budget={budget}s  (engine-final Z1)")
    print(f"{'inst':9s} | " + " ".join(f"{k[:8]:>9s}" for k in order) + " | best vs free")
    for name in names:
        prob = load(name)
        st = starts(prob)
        finals = {k: engine_final(prob, st[k], budget) for k in order}
        vals = {k: v for k, v in finals.items() if v is not None}
        best = min(vals, key=vals.get)
        free = finals.get("free")
        delta = ((vals[best] - free) / free * 100) if (free and free > 0) else 0.0
        cells = " ".join(f"{(finals[k] if finals[k] is not None else -1):>9.0f}" for k in order)
        tag = f"{best} ({delta:+.1f}% vs free)" if best != "free" else "free (none better)"
        print(f"{name:9s} | {cells} | {tag}", flush=True)


if __name__ == "__main__":
    main()
