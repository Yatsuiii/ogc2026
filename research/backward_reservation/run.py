"""Driver for the backward-reservation constructor experiments.

Usage:
  python3 run.py <instance.json> [--frac 0.35] [--tie latest]
                 [--slack 3 --geom 1 --crane 1 --work .5 --pref .5]
                 [--pos-cap 24] [--settle 0]

Prints raw objective, Z1/Z2/Z3, reserved-block on-time rate, and runtime.
Reports feasibility stage on failure. No engine settle unless --settle > 0.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(_ROOT, "dev", "_smoke_extract"))

from utils import check_feasibility  # noqa: E402
from construct import construct  # noqa: E402


def evaluate(prob_info: dict, frac: float, crit_weights: dict,
             tie_break: str, pos_cap: int) -> dict:
    t0 = time.time()
    sol, meta = construct(prob_info, frac, crit_weights, tie_break, pos_cap)
    build_s = time.time() - t0
    res = check_feasibility(prob_info, sol)
    return {
        "frac": frac, "tie": tie_break, "pos_cap": pos_cap,
        "feasible": res["feasible"], "stage": res["stage"],
        "objective": res["objective"], "Z1": res["obj1"], "Z2": res["obj2"], "Z3": res["obj3"],
        "n_placed": meta["n_placed"], "n_blocks": len(prob_info["blocks"]),
        "n_reserve": meta["n_reserve"], "reserved_ontime_rate": meta["reserved_ontime_rate"],
        "build_s": round(build_s, 2),
        "violations": res["violations"][:5] if not res["feasible"] else [],
        "_solution": sol,
    }


def _fmt(r: dict) -> str:
    if not r["feasible"]:
        return (f"frac={r['frac']:.2f} tie={r['tie']:<8} INFEASIBLE stage={r['stage']} "
                f"placed={r['n_placed']}/{r['n_blocks']} {r['build_s']}s | {r['violations']}")
    return (f"frac={r['frac']:.2f} tie={r['tie']:<8} obj={r['objective']:>14,.0f} "
            f"Z1={r['Z1']:>7.0f} Z2={r['Z2']:>7.0f} Z3={r['Z3']:>7.0f} "
            f"| resv={r['n_reserve']:>3} ontime={r['reserved_ontime_rate']*100:5.1f}% "
            f"placed={r['n_placed']}/{r['n_blocks']} {r['build_s']}s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("instance")
    ap.add_argument("--frac", type=float, default=None,
                    help="single fraction; if omitted sweeps 0,0.20,0.35,0.50")
    ap.add_argument("--tie", default="latest", choices=["latest", "pref", "earliest"])
    ap.add_argument("--slack", type=float, default=3.0)
    ap.add_argument("--geom", type=float, default=1.0)
    ap.add_argument("--crane", type=float, default=1.0)
    ap.add_argument("--work", type=float, default=0.5)
    ap.add_argument("--pref", type=float, default=0.5)
    ap.add_argument("--pos-cap", type=int, default=24)
    ap.add_argument("--out", default=None, help="write best solution JSON here")
    ap.add_argument("--out-all", default=None,
                    help="prefix; writes <prefix>_f<frac>.json for every feasible fraction")
    args = ap.parse_args()

    with open(args.instance) as f:
        prob_info = json.load(f)
    crit_weights = {"slack": args.slack, "geom": args.geom, "crane": args.crane,
                    "work": args.work, "pref": args.pref}
    fracs = [args.frac] if args.frac is not None else [0.0, 0.20, 0.35, 0.50]

    print(f"# instance={prob_info.get('name','?')} blocks={len(prob_info['blocks'])} "
          f"bays={len(prob_info['bays'])} weights={prob_info['weights']}")
    print(f"# crit_weights={crit_weights} tie={args.tie} pos_cap={args.pos_cap}")
    best = None
    for frac in fracs:
        r = evaluate(prob_info, frac, crit_weights, args.tie, args.pos_cap)
        print(_fmt(r))
        if r["feasible"] and args.out_all:
            path = f"{args.out_all}_f{int(round(frac*100)):02d}.json"
            with open(path, "w") as f:
                json.dump(r["_solution"], f)
        if r["feasible"] and (best is None or r["objective"] < best["objective"]):
            best = r
    if best and args.out:
        with open(args.out, "w") as f:
            json.dump(best["_solution"], f)
        print(f"# wrote best (frac={best['frac']:.2f}, obj={best['objective']:,.0f}) -> {args.out}")


if __name__ == "__main__":
    main()
