"""One (SUB, INST) full-algorithm() run -> one result line. Driven by ab_v20_v21.sh, which interleaves
v20 and v21 back-to-back per instance so thermal drift cancels within each pair. Separate processes are
required: both versions monkeypatch the shared utils/baseline_greedy modules and cannot coexist.
Env: SUB, INST, T(60).
"""
import json
import os
import sys
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SUB = os.environ["SUB"]
INST = os.environ["INST"]
T = float(os.environ.get("T", "60"))
sub = os.path.join(HERE, "..", SUB)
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
print(f"{SUB[-3:]:>3s} prob_{INST} T={T:.0f} feas={r['feasible']} "
      f"Z1={r['obj1']:.0f} obj={r['objective']:.0f}", flush=True)
