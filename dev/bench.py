"""
Benchmark harness: run baseline_greedy and our myalgorithm on a suite of
instances, compare objective values and per-component breakdowns.

Usage:
    python bench.py --time 60          # run on all instances in instances/
    python bench.py --time 60 --instance gen_b50_n3_s3.json
"""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import os
import sys
import time
import traceback
from contextlib import redirect_stdout
from io import StringIO

# Submission dir holds myalgorithm.py + baseline_greedy.py + utils.py
SUBMISSION_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "submission"))
INSTANCES_DIR  = os.path.join(os.path.dirname(__file__), "instances")
RESULTS_DIR    = os.path.join(os.path.dirname(__file__), "results")


def _load_modules():
    sys.path.insert(0, SUBMISSION_DIR)
    import baseline_greedy
    import myalgorithm
    import utils
    return baseline_greedy, myalgorithm, utils


def _run_one(prob: dict, algo_callable, time_limit: float, utils_mod,
             quiet: bool = True) -> dict:
    buf = StringIO()
    err = None
    t0 = time.time()
    try:
        with redirect_stdout(buf) if quiet else _nullctx():
            sol = algo_callable(prob, time_limit)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        traceback.print_exc()
        return {"feasible": False, "obj": None, "z1": None, "z2": None,
                "z3": None, "elapsed": time.time() - t0, "error": err}
    elapsed = time.time() - t0
    r = utils_mod.check_feasibility(prob, sol)
    return {
        "feasible": r["feasible"],
        "obj":      r.get("objective"),
        "z1":       r.get("obj1"),
        "z2":       r.get("obj2"),
        "z3":       r.get("obj3"),
        "elapsed":  elapsed,
        "error":    None,
    }


class _nullctx:
    def __enter__(self): return self
    def __exit__(self, *a): return False


def run_suite(instance_paths: list[str], time_limit: float,
              algos: list[str], quiet: bool = True) -> list[dict]:
    bg, ma, utils = _load_modules()

    algo_fn = {
        "baseline": bg.greedyalgorithm,
        "ours":     ma.algorithm,
    }

    rows = []
    for path in instance_paths:
        name = os.path.basename(path).replace(".json", "")
        with open(path) as f:
            prob = json.load(f)
        n_blocks = len(prob["blocks"])
        n_bays   = len(prob["bays"])

        for algo in algos:
            print(f"\n>>> {name}  algo={algo}  blocks={n_blocks} bays={n_bays}  t={time_limit:.0f}s")
            r = _run_one(prob, algo_fn[algo], time_limit, utils, quiet=quiet)
            row = {
                "instance": name,
                "blocks":   n_blocks,
                "bays":     n_bays,
                "algo":     algo,
                **r,
            }
            rows.append(row)
            obj_str = f"{r['obj']:.1f}" if r['obj'] is not None else "N/A"
            print(f"    feasible={r['feasible']}  obj={obj_str}  "
                  f"(Z1={r['z1']} Z2={r['z2']} Z3={r['z3']})  "
                  f"elapsed={r['elapsed']:.1f}s")
    return rows


def summarize(rows: list[dict]):
    # Group by instance
    by_inst: dict[str, dict] = {}
    for r in rows:
        by_inst.setdefault(r["instance"], {})[r["algo"]] = r

    print()
    print(f"{'instance':28s} {'blk':>4s} {'baseline':>10s} {'ours':>10s} "
          f"{'delta':>10s} {'%imp':>7s}")
    print("-" * 76)
    total_b = total_o = 0.0
    n_ours_wins = 0
    n_compared  = 0
    for inst, algos in by_inst.items():
        b = algos.get("baseline", {}).get("obj")
        o = algos.get("ours", {}).get("obj")
        n_b = algos.get("baseline", {}).get("blocks", "")
        if b is None or o is None:
            print(f"{inst:28s} {n_b!s:>4s} {b!s:>10s} {o!s:>10s}")
            continue
        delta = b - o
        pct = (delta / b * 100) if b else 0.0
        marker = "+" if delta > 1e-6 else (" " if abs(delta) <= 1e-6 else "-")
        print(f"{inst:28s} {n_b!s:>4s} {b:>10.1f} {o:>10.1f} "
              f"{delta:>+10.1f} {pct:>+6.2f}% {marker}")
        total_b += b
        total_o += o
        n_compared += 1
        if delta > 1e-6:
            n_ours_wins += 1
    print("-" * 76)
    if n_compared:
        avg_imp = (total_b - total_o) / total_b * 100
        print(f"sum: baseline={total_b:.1f}  ours={total_o:.1f}  "
              f"avg improvement={avg_imp:+.2f}%  wins={n_ours_wins}/{n_compared}")


def _write_csv(rows: list[dict], path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\nwrote {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--time", type=float, default=60.0,
                    help="time limit per (instance, algo) in seconds")
    ap.add_argument("--instance", type=str,
                    help="specific instance filename (relative to instances/)")
    ap.add_argument("--algos", nargs="+", default=["baseline", "ours"])
    ap.add_argument("--verbose", action="store_true",
                    help="show algorithm logs")
    ap.add_argument("--csv", type=str,
                    help="output CSV path")
    args = ap.parse_args()

    if args.instance:
        paths = [os.path.join(INSTANCES_DIR, args.instance)]
    else:
        paths = sorted(
            os.path.join(INSTANCES_DIR, f)
            for f in os.listdir(INSTANCES_DIR)
            if f.endswith(".json")
        )

    if not paths:
        print(f"no instances found in {INSTANCES_DIR}", file=sys.stderr)
        sys.exit(1)

    rows = run_suite(paths, args.time, args.algos, quiet=not args.verbose)
    summarize(rows)

    csv_path = args.csv or os.path.join(
        RESULTS_DIR,
        f"bench_t{int(args.time)}_{time.strftime('%Y%m%d_%H%M%S')}.csv")
    _write_csv(rows, csv_path)


if __name__ == "__main__":
    main()
