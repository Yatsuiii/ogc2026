#!/usr/bin/env python3
"""
Hypo 1: Search control limiting?
Measure final Z1 at varying OGC_MAX_OUTER to test if there's headroom past iter 2.

Usage:
  PYTHONHASHSEED=0 python3 dev/measure_convergence.py <sub_dir> <instance.json> <out.json> [T=300]

Outputs JSON: {outer_iter: Z1_value, ...}
"""
import sys, json, os, io, contextlib
sys.path.insert(0, sys.argv[1])
import myalgorithm as M

prob = json.load(open(sys.argv[2]))
out_path = sys.argv[3]
T = float(sys.argv[4]) if len(sys.argv) > 4 else 300.0

results = {}
for outer in range(1, 6):
    os.environ["OGC_MAX_OUTER"] = str(outer)
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, T)
        r = M.check_feasibility(prob, sol)
    z1 = r["obj1"] if r["feasible"] else float("inf")
    results[str(outer)] = float(z1)
    print(f"outer={outer}: Z1={z1:.0f}")

json.dump(results, open(out_path, "w"))
print(f"saved to {out_path}")
