"""Kill-gate for dropping the shapely confirm from _xover.

The engine only uses collision/obstruction EXISTENCE (grep: 0 reads of .intersection), and the compiled
_OVERLAP returns True only on proper edge-crossing or strict containment -- both real positive-area
overlaps. IF the compiled boolean exactly matches shapely's positive-area test on real engine pairs, the
confirm is redundant and we can return a sentinel boolean, deleting ~50% of runtime (shapely cluster).

This captures every (va, vb) pair the engine actually feeds _xover during a real run, then compares
compiled-bool vs an INDEPENDENT shapely positive-area test -- counting BOTH over-reports (compiled True,
shapely False -> would make engine over-reject) and under-reports (compiled False, shapely True -> would
miss a real collision). 0 mismatch => dropping the confirm is byte-identical => implement it.
Env: INST(38), T(8).
"""
import json
import os
import sys
import time
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sub = os.path.join(HERE, "..", "archive/submissions/submission_v20")
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
T = float(os.environ.get("T", "8"))
CAP = int(os.environ.get("CAP", "250000"))
prob = json.load(open(os.path.join(HERE, "instances2", f"prob_{INST}.json")))
w = prob["weights"]
bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bd = prob["blocks"]

pairs = []
_orig = M._xover
def _cap(va, vb):
    if len(pairs) < CAP:
        pairs.append((va, vb))
    return _orig(va, vb)
M._xover = _cap  # _collide_layers/_obstructions look _xover up as a module global -> picks this up

triv = M._trivial_feasible(prob)
a, bp, bs, bl = M._parse_solution(prob, triv)
with redirect_stdout(StringIO()):
    r0 = utils.check_feasibility(prob, triv)
    t = time.monotonic()
    M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                          a, bp, bs, bl, r0["objective"], t + T)

comp = getattr(M, "_compiled_overlap", None) is not None
print(f"compiled={comp} captured {len(pairs)} pairs (cap {CAP}) from prob_{INST} @{T:.0f}s")

over = under = 0
for va, vb in pairs:
    c = bool(M._OVERLAP(va, vb))
    pa = M._pfv(va)
    pb = M._pfv(vb)
    if pa is None or pb is None:
        s = False
    else:
        try:
            inter = pa.intersection(pb)
            s = (not inter.is_empty) and inter.area > 0
        except Exception:  # noqa: BLE001
            s = False
    if c and not s:
        over += 1
    elif s and not c:
        under += 1
print(f"over-reports (compiled True, shapely False): {over}")
print(f"under-reports (compiled False, shapely True): {under}")
print("VERDICT:", "byte-identical -> SAFE to drop confirm" if over == under == 0 else "MISMATCH -> keep confirm")
