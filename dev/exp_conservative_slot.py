"""Experiment: is the old baseline's conservative _find_earliest_slot the basin
key? Run the FULL pipeline with the new baseline module, but with only
_find_earliest_slot grafted from the old module. If prob_2/prob_12 recover the
validated objectives, conservative slot semantics is the missing ingredient.
"""
import importlib.util
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "submission"))

spec = importlib.util.spec_from_file_location(
    "old_baseline_greedy", os.path.join(HERE, "old_baseline_greedy.py"))
old_bg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old_bg)

import baseline_greedy as bg
import myalgorithm
import utils

bg._find_earliest_slot = old_bg._find_earliest_slot
print("grafted old _find_earliest_slot into new baseline", flush=True)

for name, v5, target in [("prob_2", 12510, 5480), ("prob_12", 257837, 120225)]:
    prob = json.load(open(os.path.join(HERE, "instances", f"{name}.json")))
    t0 = time.monotonic()
    with redirect_stdout(StringIO()):
        sol = myalgorithm.algorithm(prob, 180.0)
    el = time.monotonic() - t0
    with redirect_stdout(StringIO()):
        r = utils.check_feasibility(prob, sol)
    print(f"{name}: conservative-slot pipeline -> obj={r.get('objective'):,.0f} "
          f"(v5={v5:,} target={target:,}) feas={r['feasible']} {el:.0f}s",
          flush=True)
    time.sleep(45)
print("EXP DONE", flush=True)
