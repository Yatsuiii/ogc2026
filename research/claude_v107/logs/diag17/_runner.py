
import sys, os, json, time
sub, inst, T, logf = sys.argv[1], sys.argv[2], float(sys.argv[3]), sys.argv[4]
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M
prob = json.load(open(inst))
t0 = time.monotonic()
log = open(logf, "w", buffering=1)
sys.stdout = log
sol = M.algorithm(prob, T)
rc = M.check_feasibility(prob, sol)
sys.stdout = sys.__stdout__
print(json.dumps({"obj": rc["objective"] if rc["feasible"] else None,
                  "feasible": rc["feasible"],
                  "sec": round(time.monotonic() - t0, 1)}))
