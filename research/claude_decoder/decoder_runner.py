"""Subprocess entry point for the decoder-only line (construct + settle, NO v107
core arm), matching dev/_full40_runner.py's interface so it can be launched
alongside real myalgorithm.py pipeline processes for genuine BATCH=8 contention
validation. Never touches v107; imports only from v107_modules/ (read-only) and
this directory's decoder.py/search.py.

Usage: python3 decoder_runner.py <instance_json> <T> [construct_s=150]
Prints one JSON line: {obj, z1, z2, z3, feasible, sec}
"""

import contextlib
import io
import json
import sys
import time

from curves import settle_snapshot
from decoder import OrderDecoder
from search import search

inst, T = sys.argv[1], float(sys.argv[2])
construct_s = float(sys.argv[3]) if len(sys.argv) > 3 else 150.0
name = inst.split("/")[-1].replace(".json", "")

prob = json.load(open(inst))
t0 = time.monotonic()
with contextlib.redirect_stdout(io.StringIO()):
    best, _rc = search(name, construct_s, seed=1)
    dec = OrderDecoder(prob)
    st, _ck, _cost, _p, _e = dec.decode(best.order)
    sol, rc = dec.check(st)
    settle_budget = max(5.0, T - (time.monotonic() - t0))
    sol, rc = settle_snapshot(prob, sol, settle_budget)
print(json.dumps({"obj": rc["objective"] if rc["feasible"] else None,
                  "z1": rc.get("obj1"), "z2": rc.get("obj2"),
                  "z3": rc.get("obj3"), "feasible": rc["feasible"],
                  "sec": round(time.monotonic() - t0, 1)}))
