"""Crane-exit-accessibility diagnostic: is the converged base's tardiness crane-bound or occupancy-bound?

The binding constraint is geometry/crane (see [[ogc2026-geometry-bound-ceiling]]), but we have never
separated the TWO ways geometry causes tardiness:
  - ENTRY/occupancy-bound: the block could not be PLACED in its bay until late (bay full), so even
    leaving the instant processing finished it is already tardy. Tardiness = late entry.
  - EXIT/crane-bound: the block entered in time and finished processing before its due date, but its
    crane lift-out path stayed blocked by other present blocks, so it was FORCED to wait to leave.

The test is exact and needs no re-solve. In a tardiness-minimizing solution a tardy block is never
held voluntarily past its due, so any hold beyond its processing time is forced -- the crane path was
blocked. Classify each tardy block by held = (exit - entry) - processing_time:
  held >= HOLD_EPS  -> CRANE-bound (finished early, couldn't leave)
  held <  HOLD_EPS  -> ENTRY-bound (left as soon as done, entered too late)

Read: if CRANE-bound carries most of the tardiness MASS, then placing early-due blocks for exit
accessibility targets the real bottleneck -> a crane-aware placement objective is worth building. If
ENTRY-bound dominates, tardiness is raw 2D occupancy -> nothing places its way out, ceiling confirmed.

Env: INST(38), DIR(instances2), SUB(archive/submissions/submission_v26), T(180 engine budget), HOLD_EPS(1.0).
Run: python dev/crane_diag.py
"""
import json
import os
import sys
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
INST = os.environ.get("INST", "38")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances2"))
SUB = os.environ.get("SUB", "archive/submissions/submission_v26")
T = float(os.environ.get("T", "180"))
HOLD_EPS = float(os.environ.get("HOLD_EPS", "1.0"))

sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402

prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
bd = prob["blocks"]

cache = f"/tmp/ogc_crane_base_{INST}_{int(T)}.json"
if os.path.exists(cache):
    sol = json.load(open(cache))
    print(f"  loaded cached converged base {cache}", flush=True)
else:
    print(f"  building converged base (engine {T:.0f}s, gurobi off)...", flush=True)
    os.environ["OGC_GUROBI"] = "0"
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, T)
    json.dump(sol, open(cache, "w"))

r = utils.check_feasibility(prob, sol)
assert r["feasible"], "converged base is infeasible"
assignments, _, _, _ = M._parse_solution(prob, sol)

crane_mass = entry_mass = 0.0
crane_n = entry_n = 0
worst = []
for bid, info in assignments.items():
    due = bd[bid]["due_date"]
    proc = bd[bid]["processing_time"]
    tard = info["exit"] - due
    if tard <= 0:
        continue
    held = (info["exit"] - info["entry"]) - proc
    if held >= HOLD_EPS:
        crane_n += 1
        crane_mass += tard
    else:
        entry_n += 1
        entry_mass += tard
    worst.append((tard, held, bid))

total_mass = crane_mass + entry_mass
print(f"=== crane diagnostic prob_{INST}: Z1={r['obj1']:.0f}  tardy blocks={crane_n + entry_n} ===",
      flush=True)
print(f"  CRANE-bound (held>={HOLD_EPS}): {crane_n} blocks, tardiness mass {crane_mass:.0f} "
      f"({100 * crane_mass / total_mass:.0f}% of Z1)" if total_mass else "  no tardiness", flush=True)
print(f"  ENTRY-bound (left ASAP):       {entry_n} blocks, tardiness mass {entry_mass:.0f} "
      f"({100 * entry_mass / total_mass:.0f}% of Z1)" if total_mass else "", flush=True)
worst.sort(reverse=True)
print("  worst 8 (tard, held, bid):", [(round(t, 1), round(h, 1), b) for t, h, b in worst[:8]],
      flush=True)
verdict = ("CRANE-bound dominates -> crane-aware placement worth building"
           if total_mass and crane_mass > 0.5 * total_mass else
           "ENTRY/occupancy dominates -> placement cannot help, ceiling confirmed")
print(f"  --- VERDICT: {verdict} ---", flush=True)
