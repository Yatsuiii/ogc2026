"""Basin-hypothesis diagnosis: run the unchanged pipeline but with the OLD
(pre-0612) baseline module injected, on the two worst-regressed instances.
If old-start recovers the validated objectives, the regression is purely the
Phase-1 starting basin, not the engine."""
import importlib.util, json, os, sys, time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "submission"))
spec = importlib.util.spec_from_file_location(
    "baseline_greedy", os.path.join(HERE, "old_baseline_greedy.py"))
old_bg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old_bg)
sys.modules["baseline_greedy"] = old_bg

import myalgorithm, utils
assert myalgorithm.bg is old_bg, "monkeypatch failed"

for name, v5, ref in [("prob_2", 12510, 5480), ("prob_12", 257837, 120225)]:
    prob = json.load(open(os.path.join(HERE, "instances", f"{name}.json")))
    t0 = time.monotonic()
    with redirect_stdout(StringIO()):
        sol = myalgorithm.algorithm(prob, 180.0)
    el = time.monotonic() - t0
    with redirect_stdout(StringIO()):
        r = utils.check_feasibility(prob, sol)
    print(f"{name}: OLD-baseline start -> obj={r.get('objective'):,.0f} "
          f"(v5={v5:,} validated={ref:,}) feas={r['feasible']} {el:.0f}s", flush=True)
    time.sleep(45)
print("DIAG DONE", flush=True)
