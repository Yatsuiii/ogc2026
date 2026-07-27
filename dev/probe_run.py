"""Uniform deterministic probe runner: run a submission dir's algorithm on one
instance and validate with THAT dir's authoritative utils.check_feasibility.

Works for both the v95-core trees (myalgorithm exports check_feasibility) and the
thin access-router tree (only myalgorithm.algorithm), because the check always comes
from the dir's own utils module, never from myalgorithm.

Usage: probe_run.py <sub_dir> <instance_json> <out_json> <T>
Env: SHOW_LOGS=1 streams the algorithm's stdout. PYTHONHASHSEED should be set by caller.
"""
import contextlib
import io
import json
import os
import sys
import time

sub, inst, out, T = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
sys.path.insert(0, os.path.abspath(sub))

import myalgorithm as M  # noqa: E402
import utils as U  # noqa: E402

prob = json.load(open(inst))
t0 = time.monotonic()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sol = M.algorithm(prob, T)
    rc = U.check_feasibility(prob, sol)
dt = time.monotonic() - t0

if os.environ.get("SHOW_LOGS", "0") == "1":
    print(buf.getvalue(), end="")

with open(out, "w") as f:
    json.dump(sol, f, sort_keys=True, indent=0)

fs = "C" if getattr(M, "_fastslot", None) is not None else "py"
tag = os.path.basename(out).replace(".json", "")
if rc["feasible"]:
    print(f"{tag}: obj={rc['objective']:.1f} Z1={rc['obj1']:.1f} Z2={rc['obj2']:.1f} "
          f"Z3={rc['obj3']:.1f} [{dt:.0f}s fastslot={fs}] FEASIBLE")
else:
    print(f"{tag}: INFEASIBLE stage={rc.get('stage')} [{dt:.0f}s]")
    for line in buf.getvalue().splitlines()[-8:]:
        print("   |", line)
