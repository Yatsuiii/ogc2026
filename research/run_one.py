"""Run the full v29 pipeline once on one instance; print final Z1. Env-driven
(OGC_EJECT etc.) so A/B is a separate process per config -- module-level flags are
read at import, so in-process toggling would not take effect."""
import contextlib
import io
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "..", "archive/submissions/submission_v29"))

from ogc_lib import load  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

name = sys.argv[1]
budget = float(sys.argv[2]) if len(sys.argv) > 2 else 180.0
prob = load(name)
t0 = time.monotonic()
with contextlib.redirect_stdout(io.StringIO()):
    sol = M.algorithm(prob, budget)
r = M.check_feasibility(prob, sol)
tag = f"EJECT={os.environ.get('OGC_EJECT', '0')}"
print(f"RESULT {name:9s} B={budget:.0f} {tag} Z1={r['obj1']:.0f} feas={r['feasible']} ({time.monotonic()-t0:.0f}s)")
