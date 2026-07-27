"""Shadow bg._find_earliest_slot across the WHOLE algorithm() (not just the engine)
to locate where the C port diverges from Python. Reports mismatches + the phase.
Uses v28 (C available) and wraps its bg slot with a both-and-compare shim."""
import contextlib
import importlib.util
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OGC_MAX_OUTER"] = "3"
os.environ["OGC_MAX_RESTARTS"] = "4"
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["PYTHONHASHSEED"] = "0"
os.environ.setdefault("OGC_FASTSLOT_SO", os.path.join(
    HERE, "_fastslot.cpython-314-x86_64-linux-gnu.so"))

sub = os.path.join(HERE, "..", "archive/submissions/submission_v28")
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(M)
import utils  # noqa: E402

c_slot = M.bg._find_earliest_slot           # the C wrapper
py_slot = M._py_find_earliest_slot          # captured pure-Python original
stats = {"calls": 0, "mm": 0, "types": 0}


def shim(new_blk, bay, placed, sched, r_time, proc):
    stats["calls"] += 1
    c = c_slot(new_blk, bay, placed, sched, r_time, proc)
    p = py_slot(new_blk, bay, placed, sched, r_time, proc)
    ce, cx = c
    pe, px = p
    val_same = ((pe is None and ce is None) or
                (pe is not None and ce is not None
                 and float(pe) == float(ce) and float(px) == float(cx)))
    type_same = (type(pe) is type(ce)) and (type(px) is type(cx))
    if not val_same:
        stats["mm"] += 1
        if stats["mm"] <= 3:
            print(f"VALUE MISMATCH: py={p} c={c} n={len(placed)}", file=sys.stderr, flush=True)
    elif not type_same:
        stats["types"] += 1
        if stats["types"] <= 3:
            print(f"TYPE-ONLY DIFF: py={p}({type(pe).__name__}) c={c}({type(ce).__name__})",
                  file=sys.stderr, flush=True)
    return p  # return PYTHON result so the run is the pure-Python trajectory


M.bg._find_earliest_slot = shim
name = sys.argv[1] if len(sys.argv) > 1 else "prob_9"
k = int(name.split("_")[1])
path = os.path.join(HERE, "instances2" if k > 20 else "training_instances/train", f"{name}.json")
prob = json.load(open(path))
with contextlib.redirect_stdout(io.StringIO()):
    sol = M.algorithm(prob, 120)
    r = utils.check_feasibility(prob, sol)
print(f"{name}: calls={stats['calls']} value_mismatches={stats['mm']} "
      f"type_only_diffs={stats['types']} feasible={r['feasible']} obj={r.get('objective')}")
