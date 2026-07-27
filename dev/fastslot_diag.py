"""Stage-by-stage diff of the dumped mismatch case: real Python fns vs C, per candidate."""
import importlib.util
import os
import pickle
import sys
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sub = os.path.join(HERE, "..", "archive/submissions/submission_v27")
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
with redirect_stdout(StringIO()):
    spec.loader.exec_module(M)
from utils import Bay  # noqa: E402

fsp = importlib.util.spec_from_file_location(
    "_fastslot", os.path.join(HERE, f"_fastslot.cpython-{sys.version_info.major}{sys.version_info.minor}-x86_64-linux-gnu.so"))
fs = importlib.util.module_from_spec(fsp)
fsp.loader.exec_module(fs)

d = pickle.load(open("/tmp/mismatch_case.pkl", "rb"))


class FakeBlock:
    def __init__(self, bid, layers, bbox):
        self.block_id = bid
        self._layers = layers
        self._bbox = bbox

    def layers_at_pos(self):
        return self._layers

    def bounding_rect(self):
        return self._bbox


new = FakeBlock(d["new_id"], d["new_layers"], d["new_bbox"])
placed = [FakeBlock(i, l, bb) for i, (l, bb) in
          enumerate(zip(d["placed_layers"], d["placed_bboxes"]))]
sched = d["scheds"]
bay = Bay(width=d["bay_w"], height=d["bay_h"], id=0)
r_time, proc = d["r_time"], d["proc"]

cands = sorted({r_time} | {e for _, e in sched if e > r_time})
print(f"candidates: {cands}")
print(f"py={d['py']} c={d['c']}")
print(f"new layers: {len(d['new_layers'])}, placed layer counts: "
      f"{[len(l) for l in d['placed_layers']]}, scheds: {sched}")

packs = [fs.pack(l) for l in d["placed_layers"]]
np_ = fs.pack(d["new_layers"])

for cand in cands:
    entry = max(r_time, cand)
    exit_t = entry + proc
    pe = [b for b, (a, e) in zip(placed, sched) if a <= entry < e]
    s2 = bool(M._fast_entry(bay, pe, new, fast=True))
    px = [new] + [b for b, (a, e) in zip(placed, sched) if a < exit_t < e]
    s3 = bool(M._fast_exit(bay, px, new, fast=True))
    s4 = False
    for b_o, (a_o, e_o) in zip(placed, sched):
        if a_o <= entry or e_o >= exit_t:
            continue
        if M.check_collisions(bay, [new, b_o]):
            s4 = True
            break
    # C verdict for this single candidate: restrict schedule so only this candidate exists
    c_out = fs.find_slot(packs, [(float(a), float(e)) for a, e in sched],
                         np_, float(entry), float(proc))
    c_takes_this = c_out is not None and float(c_out[0]) == float(entry)
    py_feasible = not (s2 or s3 or s4)
    flag = "" if py_feasible == c_takes_this else "   <<< DIVERGES"
    print(f"entry={entry:4} exit={exit_t:4} | py: s2={int(s2)} s3={int(s3)} s4={int(s4)} "
          f"feas={int(py_feasible)} | c takes: {int(c_takes_this)}{flag}")
