"""Isolation test: is the engine deterministic once the wall-clock budget is removed?

Runs algorithm() on one instance and prints the objective. Driven by det_check.sh, which runs it
TWICE per configuration in separate processes and diffs the result. The point is to locate where the
board's run-to-run variance actually lives, given the RNG is already fixed-seeded:

  config A (fixed budget, fixed hashseed): OGC_MAX_OUTER caps the outer loop by ITERATION not time,
    OGC_RESTARTS=0 + OGC_CPSAT=0 strip the other wall-clock loops, PYTHONHASHSEED=0 pins set/dict
    order. Two runs IDENTICAL => engine is deterministic; all board variance is "how deep the
    wall-clock budget reached" (fixable only by a deterministic budget). DIFFERENT => a hidden
    non-RNG source (float order, solver, residual hash use) we must hunt.

  config B (vary hashseed): same but PYTHONHASHSEED differs between the two runs. Identical to A's
    pair => hash order does not matter. Different => set/dict iteration order leaks into the result.

Env: INST, T(120).
"""
import json
import os
import sys
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
INST = os.environ["INST"]
T = float(os.environ.get("T", "120"))
sub = os.path.join(HERE, "..", os.environ.get("SUB", "archive/submissions/submission_v21"))
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402

prob = json.load(open(os.path.join(HERE, "instances2", f"prob_{INST}.json")))
with redirect_stdout(StringIO()):
    sol = M.algorithm(prob, T)
    r = utils.check_feasibility(prob, sol)
print(f"prob_{INST} R={os.environ.get('OGC_MAX_RESTARTS','0')} "
      f"frac={os.environ.get('OGC_SHAKE_FRAC','0.125')} tardy={os.environ.get('OGC_SHAKE_TARDY','0.5')} "
      f"feas={r['feasible']} Z1={r['obj1']:.0f} obj={r['objective']:.0f}", flush=True)
