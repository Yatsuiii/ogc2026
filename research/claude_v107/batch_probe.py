"""Run ONE real full-40 batch (default instances 25-32, the production batch that
contains the biggest access winners) on a candidate directory, with the exact
harness conditions of dev/full40.py (same runner, BATCH=8, T=300, all 8 in
parallel). Compare against the canonical v107 record for those instances.

Usage: PYTHONHASHSEED=0 python3 batch_probe.py <sub_dir> <out_json> [start=25]
"""

import json
import os
import subprocess
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
RUNNER = os.path.join(ROOT, "dev", "_full40_runner.py")

sub, out = sys.argv[1], sys.argv[2]
start = int(sys.argv[3]) if len(sys.argv) > 3 else 25
T = 300.0

insts = [(f"prob_{i}",
          os.path.join(ROOT, "dev/instances" if i <= 20 else "dev/instances2",
                       f"prob_{i}.json"))
         for i in range(start, start + 8)]
ref = json.load(open(os.path.join(ROOT,
                                  "research/claude_v102/full40_claude_v1_300.json")))
t0 = time.monotonic()
procs = [(n, subprocess.Popen([sys.executable, RUNNER, sub, p, str(T)],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd=ROOT, text=True)) for n, p in insts]
results = {}
for n, p in procs:
    line = p.communicate()[0].strip().splitlines()
    results[n] = json.loads(line[-1])
    r, v = results[n], ref[n]["obj"]
    d = r["obj"] - v
    print(f"{n:>8}: {r['obj']:>13,.0f} vs v107 {v:>13,.0f}  {d:>+11,.0f} "
          f"feas={r['feasible']} [{r['sec']}s]", flush=True)

tot = sum(r["obj"] for r in results.values())
tot_ref = sum(ref[n]["obj"] for n, _ in insts)
print(f"batch total {tot:,.0f} vs v107 {tot_ref:,.0f}  {tot - tot_ref:+,.0f} "
      f"wall={time.monotonic() - t0:.0f}s")
with open(out, "w") as f:
    json.dump(results, f, indent=1, sort_keys=True)
