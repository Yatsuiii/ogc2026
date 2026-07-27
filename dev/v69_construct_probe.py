"""First-signal test: does fixing cpsat_construct.py's myopia (release-order windowing
-> EDD-adjusted windowing) let CP-SAT construction approach or beat the current
baseline+engine pipeline, on a dense local proxy? Targets archive/submissions/submission_v69.

Compares, at roughly equal total budget:
  A(release) = old myopic construct + engine polish
  A(edd)     = fixed-order construct + engine polish
  C          = current full pipeline (baseline + engine + tail phases)
If A(edd) materially beats A(release) and approaches C, the axis is alive and worth
scaling. If A(edd) still loses badly to C, construction-from-scratch is confirmed dead
regardless of window order -- the greedy+engine basin really is the strong one.
"""
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "archive/submissions/submission_v69"))
sys.path.insert(0, HERE)

import cpsat_construct as C  # noqa: E402
import myalgorithm as M      # noqa: E402
import utils                 # noqa: E402
from utils import Bay        # noqa: E402

INST = os.environ.get("INST", "26")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BC = float(os.environ.get("BC", "90"))
BP = float(os.environ.get("BP", "90"))
WIN = int(os.environ.get("WIN", "10"))
CANDS = int(os.environ.get("CANDS", "12"))
CPSAT_T = float(os.environ.get("CPSAT_T", "15"))


def _engine_from(prob, base_sol, budget):
    bd = prob["blocks"]
    w = prob["weights"]
    bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, base_sol)
        if not r0["feasible"]:
            return base_sol, r0
        a, bp, bs, bl = M._parse_solution(prob, base_sol)
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], time.monotonic() + budget)
    return sol, utils.check_feasibility(prob, sol)


def _line(tag, r):
    if not r["feasible"]:
        return f"  {tag:28s}: INFEASIBLE stage={r.get('stage')}"
    return (f"  {tag:28s}: obj={r['objective']:>14.0f}  Z1={r['obj1']:.0f} "
            f"Z2={r['obj2']:.0f} Z3={r['obj3']:.0f}")


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    print(f"=== v69 construct probe prob_{INST} ({len(prob['blocks'])} blocks, "
          f"{len(prob['bays'])} bays)  BC={BC:.0f} BP={BP:.0f} win={WIN} "
          f"cands={CANDS} cpsat_t={CPSAT_T:.0f} ===", flush=True)

    for mode in ("release", "edd"):
        t = time.monotonic()
        sol_c, (nw, ncp, nfb) = C.construct(prob, BC, win=WIN, cands=CANDS,
                                            cpsat_t=CPSAT_T, order_mode=mode)
        rc = utils.check_feasibility(prob, sol_c)
        print(f"  [{mode} construct {time.monotonic()-t:.0f}s: {nw} windows, "
              f"{ncp} via CP-SAT, {nfb} fallback]", flush=True)
        print(_line(f"A1 {mode}-construct (raw)", rc), flush=True)
        if rc["feasible"]:
            sol_cp, rcp = _engine_from(prob, sol_c, BP)
            print(_line(f"A2 {mode}-construct + engine", rcp), flush=True)

    t = time.monotonic()
    with redirect_stdout(StringIO()):
        rf = utils.check_feasibility(prob, M.algorithm(prob, BC + BP))
    print(f"  [pipeline {time.monotonic()-t:.0f}s]", flush=True)
    print(_line(f"C current-pipeline {BC+BP:.0f}s", rf), flush=True)
    print("=== CONSTRUCT PROBE DONE ===", flush=True)


if __name__ == "__main__":
    main()
