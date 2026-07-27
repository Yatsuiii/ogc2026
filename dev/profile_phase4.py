#!/usr/bin/env python3
"""
Hypo 2: Is Phase-4 wasting budget or is the limit real?
Instrument Phase-4 restart loop to measure per-restart gains vs time.

Usage:
  PYTHONHASHSEED=0 OGC_PROFILE_P4=1 python3 dev/run_one.py <sub> <inst> <out.json> 300

Outputs: per-restart gains logged to stdout; final objective to out.json
"""
import sys, json, time
sys.path.insert(0, "archive/submissions/submission_v39")
import myalgorithm as M

prob = json.load(open(sys.argv[2]))
out_path = sys.argv[3]
T = float(sys.argv[4])

# Monkey-patch to instrument Phase-4
orig_phase4 = M._phase_restarts
restarts_log = []
t_phase4_start = None

def instrumented_phase4(*args, **kwargs):
    global t_phase4_start
    if t_phase4_start is None:
        t_phase4_start = time.monotonic()

    # Call original; it returns (best_sol, best_obj)
    result = orig_phase4(*args, **kwargs)

    # Log the restart
    elapsed = time.monotonic() - t_phase4_start
    best_sol, best_obj = result
    r = M.check_feasibility(prob, best_sol)
    z1 = r["obj1"] if r["feasible"] else float("inf")
    restarts_log.append({"time": round(elapsed, 1), "Z1": round(z1, 0)})

    return result

M._phase_restarts = instrumented_phase4

# Run algorithm
sol = M.algorithm(prob, T)
r = M.check_feasibility(prob, sol)

# Output
json.dump({"objective": r["objective"], "Z1": r["obj1"], "feasible": r["feasible"]}, open(out_path, "w"))
print(f"Phase-4 restarts (prob instance {sys.argv[2]}):")
for i, log in enumerate(restarts_log, 1):
    print(f"  restart {i}: Z1={log['Z1']:.0f} time={log['time']:.1f}s")
if restarts_log:
    first_z1 = restarts_log[0]["Z1"]
    last_z1 = restarts_log[-1]["Z1"]
    improvement = (first_z1 - last_z1) / first_z1 * 100 if first_z1 else 0
    print(f"  total improvement: {improvement:+.1f}% over {len(restarts_log)} restarts")
