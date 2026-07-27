
import sys, os, time
sub, inst, T = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M
import json
prob = json.load(open(inst))
t0 = time.monotonic()

class TimestampedStdout:
    def __init__(self, f):
        self.f = f
    def write(self, s):
        for line in s.splitlines():
            if line.strip():
                self.f.write(f"[t={time.monotonic()-t0:7.2f}s] {line}\n")
        return len(s)
    def flush(self):
        self.f.flush()

sys.stdout = TimestampedStdout(sys.stdout)
sol = M.algorithm(prob, T)
rc = M.check_feasibility(prob, sol)
print(f"[t={time.monotonic()-t0:7.2f}s] [Result] feasible={rc['feasible']} obj={rc.get('objective')}")
