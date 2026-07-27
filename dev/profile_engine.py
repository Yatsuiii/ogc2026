#!/usr/bin/env python3
"""
Engine profiling: per-iteration gains vs time.
Measures Z1 reduction per engine iteration to see if it hits diminishing returns.

Usage:
  PYTHONHASHSEED=0 python3 dev/profile_engine.py <sub> <inst> <out.json> [T=300]

Outputs: per-iteration progress logged to stdout; final objective to out.json
"""
import sys, json, time
sys.path.insert(0, sys.argv[1])
import myalgorithm as M

prob = json.load(open(sys.argv[2]))
out_path = sys.argv[3]
T = float(sys.argv[4]) if len(sys.argv) > 4 else 300.0

# Monkey-patch the engine's main loop to log per-iteration progress
orig_engine = M._engine_phase
engine_log = []
t_engine_start = None

def instrumented_engine(*args, **kwargs):
    global t_engine_start
    if t_engine_start is None:
        t_engine_start = time.monotonic()

    # Call original engine
    result = orig_engine(*args, **kwargs)

    # Log completion
    elapsed = time.monotonic() - t_engine_start
    best_sol, best_obj = result
    r = M.check_feasibility(prob, best_sol)
    z1 = r["obj1"] if r["feasible"] else float("inf")
    engine_log.append({"time": round(elapsed, 1), "Z1": round(z1, 0), "obj": round(r["objective"], 0)})

    return result

M._engine_phase = instrumented_engine

# Run algorithm (this will call the instrumented engine)
sol = M.algorithm(prob, T)
r = M.check_feasibility(prob, sol)

# Output
json.dump({"objective": r["objective"], "Z1": r["obj1"], "feasible": r["feasible"]}, open(out_path, "w"))
print(f"Engine profile (prob instance {sys.argv[2]}):")
if engine_log:
    for i, log in enumerate(engine_log, 1):
        print(f"  engine run {i}: Z1={log['Z1']:.0f} obj={log['obj']:.0f} time={log['time']:.1f}s")
    first_z1 = engine_log[0]["Z1"]
    last_z1 = engine_log[-1]["Z1"]
    improvement = (first_z1 - last_z1) / first_z1 * 100 if first_z1 else 0
    print(f"  total: {improvement:+.1f}% improvement")
else:
    print("  (engine called 0 times, or instrumentation failed)")
