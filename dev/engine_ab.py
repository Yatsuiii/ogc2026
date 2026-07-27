"""Throughput A/B: run SUB's engine from a trivial base for T seconds on prob_INST, report final Z1.
v16 vs v19 must run in SEPARATE processes (v19 monkeypatches shared modules, so they can't coexist).
Interleave the two across reps to cancel thermal drift; v19 should reach a lower (or equal) Z1 in the
same wall-clock if the faster geometry translates to deeper descent.
Env: SUB(archive/submissions/submission_v19), INST(38), T(90). Run e.g.: SUB=archive/submissions/submission_v16 python dev/engine_ab.py
"""
import json
import os
import sys
import time
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SUB = os.environ.get("SUB", "archive/submissions/submission_v19")
sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
T = float(os.environ.get("T", "90"))
prob = json.load(open(os.path.join(HERE, "instances2", f"prob_{INST}.json")))
bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
triv = M._trivial_feasible(prob)
a, bp, bs, bl = M._parse_solution(prob, triv)
t = time.monotonic()
with redirect_stdout(StringIO()):
    r0 = utils.check_feasibility(prob, triv)
    sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                   a, bp, bs, bl, r0["objective"], t + T)
    r = utils.check_feasibility(prob, sol)
comp = getattr(M, "_compiled_overlap", None) is not None
print(f"{SUB:16s} prob_{INST} @{T:.0f}s compiled={comp} "
      f"slice_passes={getattr(M, '_SLICE_PASSES', 0)}: "
      f"feasible={r['feasible']} Z1={r['obj1']:.0f} obj={r['objective']:.0f}", flush=True)
