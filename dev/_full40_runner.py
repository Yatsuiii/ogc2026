
import sys, os, json, time, io, contextlib
sub, inst, T = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M
prob = json.load(open(inst))
t0 = time.monotonic()
with contextlib.redirect_stdout(io.StringIO()):
    sol = M.algorithm(prob, T)
    rc = M.check_feasibility(prob, sol)
print(json.dumps({"obj": rc["objective"] if rc["feasible"] else None,
                  "z1": rc.get("obj1"), "z2": rc.get("obj2"), "z3": rc.get("obj3"),
                  "feasible": rc["feasible"], "sec": round(time.monotonic() - t0, 1)}))
