"""Shadow the compiled non-strict slot against the Python conservative slot.

Runs one real pipeline instance with Phase-4 capped to the legacy skip plus
conservative rebuild. In retime-on tardy mode, cur 0 is skipped and cur 1 uses
_c_find_earliest_slot_ns, so every conservative slot call is compared against
the pure-Python _conservative_slot.
"""
import contextlib
import io
import json
import os
import sys
import time


os.environ.setdefault("OGC_MAX_RESTARTS", "2")
os.environ.setdefault("OGC_CP_RETIME", "1")
os.environ.setdefault("OGC_CPSAT", "0")
os.environ.setdefault("OGC_XBAY", "0")

sub, inst, limit = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(sub))

import myalgorithm as M  # noqa: E402


if M._c_find_earliest_slot_ns is None:
    raise SystemExit("compiled non-strict slot did not load")

orig_c = M._c_find_earliest_slot_ns
stats = {"calls": 0, "diffs": 0}
first_diff = None


def shadow(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc):
    global first_diff
    c_out = orig_c(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
    py_out = M._conservative_slot(
        new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
    stats["calls"] += 1
    if c_out != py_out:
        stats["diffs"] += 1
        if first_diff is None:
            first_diff = {
                "c": c_out,
                "py": py_out,
                "r_time": r_time,
                "proc": proc,
                "placed": len(placed_in_bay),
            }
    return c_out


M._c_find_earliest_slot_ns = shadow

prob = json.load(open(inst))
t0 = time.monotonic()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sol = M.algorithm(prob, limit)
rc = M.check_feasibility(prob, sol)

print(json.dumps({
    "feasible": rc["feasible"],
    "objective": rc.get("objective"),
    "z1": rc.get("obj1"),
    "sec": round(time.monotonic() - t0, 1),
    "calls": stats["calls"],
    "diffs": stats["diffs"],
    "first_diff": first_diff,
    "phase4_seen": "[Alg] Phase 4: restarts" in buf.getvalue(),
}, sort_keys=True))
