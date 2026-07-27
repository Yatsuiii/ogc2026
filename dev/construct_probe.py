"""First-milestone signal for the rebuild: does CP-SAT construction reach a better BASIN than the
current greedy-construct + engine-polish?

Compares, at equal total budget:
  A) CP-SAT construct (BC) -> then engine polish (BP)
  B) engine from a trivial base (BC+BP)         <- the current pipeline's quality, no slow baseline
If A < B on the full objective, optimization-first construction lands in a better basin -> the
rebuild is worth scaling. Also reports raw construct quality and CP-SAT-vs-fallback window counts.

Env: INST(26), DIR(instances2), BC(60), BP(60), WIN(10), CANDS(12), CPSAT_T(15). Run: python dev/construct_probe.py
"""
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "archive/submissions/submission_v16"))
sys.path.insert(0, HERE)

import cpsat_construct as C  # noqa: E402
import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "26")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BC = float(os.environ.get("BC", "60"))
BP = float(os.environ.get("BP", "60"))
BL = float(os.environ.get("BL", "0"))  # optional long engine-from-trivial bar (convergence check)
WIN = int(os.environ.get("WIN", "10"))
CANDS = int(os.environ.get("CANDS", "12"))
CPSAT_T = float(os.environ.get("CPSAT_T", "15"))


def _obj(prob, sol):
    return utils.check_feasibility(prob, sol)


def _engine_from(prob, base_sol, budget):
    bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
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
        return f"  {tag:26s}: INFEASIBLE stage={r.get('stage')}"
    return (f"  {tag:26s}: obj={r['objective']:>14.0f}  Z1={r['obj1']:.0f} "
            f"Z2={r['obj2']:.0f} Z3={r['obj3']:.0f}")


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    print(f"=== construct probe prob_{INST} ({len(prob['blocks'])} blocks, {len(prob['bays'])} bays)  "
          f"BC={BC:.0f} BP={BP:.0f} win={WIN} cands={CANDS} cpsat_t={CPSAT_T:.0f} ===", flush=True)

    t = time.monotonic()
    sol_c, (nw, ncp, nfb) = C.construct(prob, BC, win=WIN, cands=CANDS, cpsat_t=CPSAT_T)
    rc = _obj(prob, sol_c)
    print(f"  [construct {time.monotonic()-t:.0f}s: {nw} windows, {ncp} via CP-SAT, {nfb} fallback]", flush=True)
    print(_line("A1 cpsat-construct (raw)", rc), flush=True)
    if rc["feasible"]:
        sol_cp, rcp = _engine_from(prob, sol_c, BP)
        print(_line("A2 construct + engine", rcp), flush=True)
    else:
        rcp = rc

    triv = M._trivial_feasible(prob)
    _sol_e, re = _engine_from(prob, triv, BC + BP)
    print(_line("B  engine-from-trivial", re), flush=True)

    if rcp["feasible"] and re["feasible"]:
        d = re["objective"] - rcp["objective"]
        pct = 100.0 * d / re["objective"] if re["objective"] > 0 else 0.0
        verdict = "BETTER BASIN" if pct >= 2 else "marginal" if pct >= 0.5 else "no better"
        print(f"  >>> A2 vs B(equal budget): {d:+.0f} ({pct:+.2f}%)  [{verdict}]", flush=True)

    if BL > 0:
        _sol_l, rl = _engine_from(prob, M._trivial_feasible(prob), BL)
        print(_line(f"B_LONG engine-trivial {BL:.0f}s", rl), flush=True)
        if rcp["feasible"] and rl["feasible"]:
            d = rl["objective"] - rcp["objective"]
            pct = 100.0 * d / rl["objective"] if rl["objective"] > 0 else 0.0
            tag = "REAL BETTER BASIN" if pct >= 2 else "acceleration only" if pct > -2 else "B_LONG wins"
            print(f"  >>> A2({BC+BP:.0f}s) vs B_LONG({BL:.0f}s): {d:+.0f} ({pct:+.2f}%)  [{tag}]", flush=True)

    if os.environ.get("FULL") == "1":
        with redirect_stdout(StringIO()):
            rf = _obj(prob, M.algorithm(prob, BC + BP))
        print(_line(f"C current-pipeline {BC+BP:.0f}s", rf), flush=True)
        if rcp["feasible"] and rf["feasible"]:
            d = rf["objective"] - rcp["objective"]
            pct = 100.0 * d / rf["objective"] if rf["objective"] > 0 else 0.0
            tag = "CONSTRUCT WINS" if pct >= 2 else "tie" if pct > -2 else "pipeline wins"
            print(f"  >>> A2 vs CURRENT PIPELINE (equal budget): {d:+.0f} ({pct:+.2f}%)  [{tag}]", flush=True)


if __name__ == "__main__":
    main()
