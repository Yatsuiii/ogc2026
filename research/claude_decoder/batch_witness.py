"""Real BATCH=8 witness: launch one full production batch (8 instances, all
concurrent, T=300 each) with SELECTED instances run through the decoder-only
line (decoder_runner.py) and every other instance run through the real,
untouched v107 pipeline (dev/_full40_runner.py against the archived v107 tree).
This reproduces the exact CPU contention a real full-40 run would apply if the
decoder replaced v107's result on the selected instances, without needing any
router/integration code yet.

Usage: PYTHONHASHSEED=0 python3 batch_witness.py <batch_start> <decoder_instances_csv>
  e.g. python3 batch_witness.py 33 33,35,39
"""

import json
import os
import subprocess
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"
DECODER_DIR = os.path.dirname(os.path.abspath(__file__))
# v107_modules/ is this line's own read-only extraction of archive/artifacts/submission_v107_cheapgate.zip
# (verified byte-identical to the zip at setup time) -- reused here as the pristine
# pipeline reference so the witness never depends on any other session's work dir,
# which may carry unpromoted experiments (e.g. archive/workspaces/submission_claude_v107_work's retime port).
V107 = os.path.join(DECODER_DIR, "v107_modules")
PIPE_RUNNER = os.path.join(ROOT, "dev", "_full40_runner.py")
DEC_RUNNER = os.path.join(DECODER_DIR, "decoder_runner.py")

start = int(sys.argv[1])
decoder_ids = {int(x) for x in sys.argv[2].split(",")}
T = 300.0

ref_path = os.path.join(ROOT, "research/claude_v107/full40_claude_v3_300.json")
ref = json.load(open(ref_path)) if os.path.exists(ref_path) else {}
v107_ref_path = os.path.join(ROOT, "research/claude_v102/full40_claude_v1_300.json")
v107_ref = json.load(open(v107_ref_path)) if os.path.exists(v107_ref_path) else {}

insts = [(f"prob_{i}",
          os.path.join(ROOT, "dev/instances" if i <= 20 else "dev/instances2",
                       f"prob_{i}.json"), i in decoder_ids)
         for i in range(start, start + 8)]

t0 = time.monotonic()
procs = []
for name, path, is_decoder in insts:
    if is_decoder:
        cmd = [sys.executable, DEC_RUNNER, path, str(T)]
        cwd = DECODER_DIR
    else:
        cmd = [sys.executable, PIPE_RUNNER, V107, path, str(T)]
        cwd = ROOT
    procs.append((name, is_decoder,
                  subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, cwd=cwd, text=True)))

results = {}
for name, is_decoder, p in procs:
    line = p.communicate()[0].strip().splitlines()
    results[name] = json.loads(line[-1])
    r = results[name]
    v = v107_ref.get(name, {}).get("obj")
    tag = "DECODER" if is_decoder else "pipeline"
    obj_str = f"{r['obj']:,.0f}" if r["obj"] else "None"
    delta = f"  ({(r['obj'] / v - 1) * 100:+.2f}% vs v107 {v:,.0f})" if v and r["obj"] else ""
    print(f"{name:>8} [{tag:8}]: {obj_str:>14} "
          f"feas={r['feasible']} [{r['sec']}s]{delta}", flush=True)

wall = time.monotonic() - t0
print(f"batch [{start}-{start + 7}] wall={wall:.0f}s")
out = os.path.join(DECODER_DIR, f"witness_batch{start}.json")
with open(out, "w") as f:
    json.dump(results, f, indent=1, sort_keys=True)
print(f"wrote {out}")
