"""Contention-aware phase ROI + CP-SAT worker-oversubscription audit.

Runs prob_26/27/33/38 SIMULTANEOUSLY (the four target cells), padded with 4 filler
instances to match real BATCH=8 contention, once per `OGC_CPSAT_WORKERS` config. Each
target run's stdout is captured with a wall-clock timestamp per line so phase
boundaries (the existing "[Alg] Phase N: ..." / "... accepted/rejected" prints) can be
turned into start-objective / end-objective / seconds / gain-per-second per phase.

Usage:
  PYTHONHASHSEED=0 python3 dev/phase_roi_audit.py <sub_dir> <T> <out_prefix> [KEY=VAL ...]

Any KEY=VAL pairs are set as environment variables for the run (e.g. OGC_CP_RETIME_T=4,
OGC_CP_RETIME=0, OGC_CPSAT_WORKERS=2).
"""
import json
import os
import subprocess
import sys

ROOT = "/home/Yatsuiii/ogc2026"
TARGETS = [26, 27, 33, 38]
FILLERS = [1, 2, 3, 4]  # cheap/fast instances, padding to 8-way real contention


def inst_path(n: int) -> str:
    sub = "dev/instances" if n <= 20 else "dev/instances2"
    return os.path.join(ROOT, sub, f"prob_{n}.json")


TIMED_RUNNER = r"""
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
"""


def main():
    sub_dir, T, out_prefix = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    extra_env = dict(kv.split("=", 1) for kv in sys.argv[4:])

    runner = os.path.join(ROOT, "dev", "_phase_roi_runner.py")
    with open(runner, "w") as f:
        f.write(TIMED_RUNNER)

    env = dict(os.environ)
    env.update(extra_env)
    env["PYTHONHASHSEED"] = "0"

    procs = {}
    logs = {}
    for n in TARGETS + FILLERS:
        log_path = f"/tmp/claude-1000/-home-Yatsuiii-ogc2026/571f2696-75c6-4ca2-b85d-10356b068323/scratchpad/roi_{out_prefix}_p{n}.log"
        logs[n] = log_path
        lf = open(log_path, "w")
        p = subprocess.Popen([sys.executable, runner, sub_dir, inst_path(n), str(T)],
                             stdout=lf, stderr=subprocess.STDOUT, cwd=ROOT, env=env)
        procs[n] = (p, lf)

    print(f"Launched {len(procs)} processes (targets={TARGETS}, fillers={FILLERS}), "
          f"env={extra_env}, T={T}s")
    for n, (p, lf) in procs.items():
        p.wait()
        lf.close()

    print(f"All done. Target logs: {[logs[n] for n in TARGETS]}")
    with open(f"dev/roi_manifest_{out_prefix}.json", "w") as f:
        json.dump({str(n): logs[n] for n in TARGETS}, f, indent=2)


if __name__ == "__main__":
    main()
