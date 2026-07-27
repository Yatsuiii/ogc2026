"""Deterministic single-run harness: load a submission dir's myalgorithm, run
algorithm(prob, T), dump the sorted solution JSON, print one result line.

Usage: run_one.py <sub_dir> <instance_json> <out_json> <T>
Config comes from the environment (OGC_MAX_OUTER etc. set by the caller).
"""
import sys, os, json, time, io, contextlib

sub, inst, out, T = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M

prob = json.load(open(inst))
t0 = time.monotonic()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sol = M.algorithm(prob, T)
    rc = M.check_feasibility(prob, sol)
dt = time.monotonic() - t0

if os.environ.get("SHOW_LOGS", "0") == "1":
    print(buf.getvalue(), end="")

with open(out, "w") as f:
    json.dump(sol, f, sort_keys=True, indent=0)

fs = "C" if getattr(M, "_fastslot", None) is not None else "py"
tag = os.path.basename(out).replace(".json", "")
if rc["feasible"]:
    print(f"{tag}: obj={rc['objective']:.1f} Z1={rc['obj1']:.1f} Z2={rc['obj2']:.1f} "
          f"Z3={rc['obj3']:.1f} [{dt:.0f}s fastslot={fs}]")
else:
    print(f"{tag}: INFEASIBLE stage={rc['stage']} [{dt:.0f}s]")
    for line in buf.getvalue().splitlines()[-5:]:
        print("   |", line)
