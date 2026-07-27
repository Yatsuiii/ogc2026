"""Diagnostic: confirm the cross-bay window actually offers candidates in OTHER bays (else CP-SAT
can never relocate and 0-accepts are a bug, not a true 'no headroom'). Uses the cached base."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "archive/submissions/submission_v16"))
sys.path.insert(0, HERE)

import myalgorithm as M  # noqa: E402
import xbay_repair as X  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "21")
ENGINE_T = int(os.environ.get("ENGINE_T", "40"))
prob = json.load(open(os.path.join(HERE, "instances2", f"prob_{INST}.json")))
base = json.load(open(f"/tmp/ogc_xbase_{INST}_{ENGINE_T}.json"))
asg, _, _, _ = M._parse_solution(prob, base)
bd = prob["blocks"]
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]

load = X._bay_loads(asg, bd, len(bays))
print(f"bay workloads = {[round(x) for x in load]}")
sel = X._select_window_xbay(prob, asg, bd, bays, 8, 8, 1)
if sel is None:
    print("no window (base has no tardy blocks)")
    sys.exit()
src, cand_bays, window, _fbb, cand, _h = sel
print(f"src bay={src}  cand_bays={cand_bays}  window={window}")
for b in window:
    dist = {}
    for (bj, x, y, o) in cand[b]:
        dist[bj] = dist.get(bj, 0) + 1
    tard = max(0, asg[b]["exit"] - bd[b]["due_date"])
    print(f"  block {b}: tard={tard} cur_bay={asg[b]['bay_id']} n_cands={len(cand[b])} by_bay={dist}")
