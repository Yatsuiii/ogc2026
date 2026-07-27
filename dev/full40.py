"""Full-40 wall-shaped benchmark: run one submission on all 40 training instances
at a fixed wall budget, in parallel batches (default 8) to keep runs contention-clean.
Writes one JSON of {instance: {obj, z1, z2, z3, feasible, sec}} per version.

Usage: PYTHONHASHSEED=0 python3 full40.py <sub_dir> <out_json> [T=180] [batch=8]
"""
import sys, os, json, subprocess, time

sub, out = sys.argv[1], sys.argv[2]
T = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0
BATCH = int(sys.argv[4]) if len(sys.argv) > 4 else 8
ROOT = "/home/Yatsuiii/ogc2026"
SCR = os.path.dirname(os.path.abspath(__file__))

RUNNER = r"""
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
"""
rpath = os.path.join(SCR, "_full40_runner.py")
with open(rpath, "w") as f:
    f.write(RUNNER)

insts = [(f"prob_{i}", os.path.join(ROOT, "dev/instances" if i <= 20 else "dev/instances2",
                                    f"prob_{i}.json")) for i in range(1, 41)]
results = {}
t_all = time.monotonic()
for b in range(0, len(insts), BATCH):
    procs = []
    for name, path in insts[b:b + BATCH]:
        p = subprocess.Popen([sys.executable, rpath, sub, path, str(T)],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             cwd=ROOT, text=True)
        procs.append((name, p))
    for name, p in procs:
        line = p.communicate()[0].strip().splitlines()
        try:
            results[name] = json.loads(line[-1])
        except Exception:
            results[name] = {"obj": None, "feasible": False, "sec": -1}
        r = results[name]
        print(f"{name:>8}: obj={r['obj']} [{r['sec']}s]", flush=True)

with open(out, "w") as f:
    json.dump(results, f, indent=1, sort_keys=True)
feas = sum(1 for r in results.values() if r["feasible"])
print(f"DONE {sub}: {feas}/40 feasible, wall={time.monotonic()-t_all:.0f}s -> {out}")
