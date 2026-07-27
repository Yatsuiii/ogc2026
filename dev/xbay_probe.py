"""Stage-1 KILL-GATE: does exact cross-bay CP-SAT relocation beat a fully-converged base?

Builds a well-converged base (trivial -> engine for ENGINE_T; _reinsertion_engine runs
_bay_rebalance_pass internally, so the base already contains the heuristic cross-bay Z2/Z3 work),
caches it, then runs cross-bay CP-SAT repair and reports the change in the FULL objective and the
per-component Z1/Z2/Z3. Deterministic given the cached base. A well-converged base avoids the
starved-base artifact that inflated past CP-SAT numbers (see ogc2026-cpsat-breakthrough).

PASS if the full objective drops >= ~2-3% repeatably across the dense set (real cross-bay headroom);
FAIL if < ~1% (the cross-bay ceiling is real). Env: INST(38), DIR(instances2), ENGINE_T(300),
REPAIR_T(90), WIN(8), CANDS(8), CPSAT_T(20), ALT(1).

Run: python dev/xbay_probe.py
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

import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
import xbay_repair as X  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
ENGINE_T = float(os.environ.get("ENGINE_T", "300"))
REPAIR_T = float(os.environ.get("REPAIR_T", "90"))
WIN = int(os.environ.get("WIN", "8"))
CANDS = int(os.environ.get("CANDS", "8"))
CPSAT_T = float(os.environ.get("CPSAT_T", "20"))
ALT = int(os.environ.get("ALT", "1"))
DST = int(os.environ.get("DST", "0"))


def converged_base(prob):
    path = f"/tmp/ogc_xbase_{INST}_{int(ENGINE_T)}.json"
    if os.path.exists(path):
        return json.load(open(path))
    bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    triv = M._trivial_feasible(prob)
    a, bp, bs, bl = M._parse_solution(prob, triv)
    t = time.monotonic()
    print(f"  building converged base (engine {ENGINE_T:.0f}s, one-time, cached)...", flush=True)
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, triv)
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], t + ENGINE_T)
    json.dump(sol, open(path, "w"))
    print(f"  base built + cached in {time.monotonic()-t:.0f}s", flush=True)
    return sol


def comps(prob, asg):
    return utils.check_feasibility(prob, {"operations": M._build_operations(asg)})


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    print(f"=== xbay kill-gate prob_{INST} ({len(prob['blocks'])} blocks, {len(prob['bays'])} bays)  "
          f"win={WIN} cands={CANDS} alt={ALT} cpsat_t={CPSAT_T:.0f} ===", flush=True)
    base = converged_base(prob)
    asg, _, _, _ = M._parse_solution(prob, base)
    r0 = comps(prob, asg)
    assert r0["feasible"], "base infeasible"
    print(f"  base : obj={r0['objective']:>14.0f}  Z1={r0['obj1']:.0f} Z2={r0['obj2']:.0f} "
          f"Z3={r0['obj3']:.0f}", flush=True)
    t = time.monotonic()
    n, _final = X.repair_xbay(prob, asg, t + REPAIR_T, win=WIN, cands=CANDS, cpsat_t=CPSAT_T,
                              alt_bays=ALT, dst_take=DST)
    r1 = comps(prob, asg)
    assert r1["feasible"], "repaired infeasible -- gate BUG"
    d = r0["objective"] - r1["objective"]
    pct = 100.0 * d / r0["objective"] if r0["objective"] > 0 else 0.0
    verdict = "HEADROOM" if pct >= 2 else "marginal" if pct >= 0.5 else "NONE"
    print(f"  xbay : {n} cross-bay relocations accepted ({time.monotonic()-t:.0f}s)", flush=True)
    print(f"  after: obj={r1['objective']:>14.0f}  Z1={r1['obj1']:.0f} Z2={r1['obj2']:.0f} "
          f"Z3={r1['obj3']:.0f}", flush=True)
    print(f"  >>> objective {d:+.0f}  ({pct:+.2f}%)   [{verdict}]", flush=True)


if __name__ == "__main__":
    main()
