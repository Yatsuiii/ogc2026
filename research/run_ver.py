"""Run a specific submission version's pipeline on one instance; print Z1.
Usage: run_ver.py <submission_dir> <prob_name> <budget>
Version dirs are mutually exclusive imports (compiled extensions) -> one per process.
Env (OGC_MAX_OUTER, OGC_MAX_RESTARTS, OGC_EJECT ...) drives config for A/B."""
import contextlib
import io
import os
import sys

sub, name = sys.argv[1], sys.argv[2]
budget = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)                                   # ogc_lib
sys.path.insert(0, os.path.join(_HERE, "..", sub))          # this version's modules (first)

from ogc_lib import load  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

prob = load(name)
with contextlib.redirect_stdout(io.StringIO()):
    sol = M.algorithm(prob, budget)
r = M.check_feasibility(prob, sol)
print(f"{sub:15s} {name:9s} OUTER={os.environ.get('OGC_MAX_OUTER','0')} "
      f"RST={os.environ.get('OGC_MAX_RESTARTS','0')} EJECT={os.environ.get('OGC_EJECT','0')} "
      f"Z1={r['obj1']:.0f} feas={r['feasible']}")
