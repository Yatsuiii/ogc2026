"""Measure the v18 geometry speedup on a FIXED workload (thermal-robust).

Capture real (args) of check_collisions/check_entry/check_exit from a short engine run, then time
the original vs the fast replica over that fixed captured workload, INTERLEAVED round-by-round so
thermal drift cancels. Deterministic workload => the ratio is a trustworthy per-call speedup,
unlike a wall-clock-coupled quality A/B.

Run: python dev/bench_geom.py
"""
import json, sys, time, importlib.util
from io import StringIO
from contextlib import redirect_stdout

sub = "archive/submissions/submission_v18"; sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils
from utils import Bay
import baseline_greedy as bg

CAP = {"collisions": [], "entry": [], "exit": []}
LIMIT = 6000


def _capture(name, fast):
    store = CAP[name]

    def rec(*args, **kw):
        if len(store) < LIMIT:
            store.append((args, kw))
        return fast(*args, **kw)
    return rec


for _ns in (M, bg):
    _ns.check_collisions = _capture("collisions", M._fast_check_collisions)
    _ns.check_entry = _capture("entry", M._fast_check_entry)
    _ns.check_exit = _capture("exit", M._fast_check_exit)

prob = json.load(open("dev/instances2/prob_38.json"))
bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT = 16
triv = M._trivial_feasible(prob)
a, bp, bs, bl = M._parse_solution(prob, triv)
with redirect_stdout(StringIO()):
    r0 = utils.check_feasibility(prob, triv)
    M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                          a, bp, bs, bl, r0["objective"], time.monotonic() + 8)


def _time(fn, samples, reps):
    t = time.perf_counter()
    for _ in range(reps):
        for args, kw in samples:
            fn(*args, **kw)
    return time.perf_counter() - t


BENCH = [("collisions", M._orig_check_collisions, M._fast_check_collisions),
         ("entry", M._orig_check_entry, M._fast_check_entry),
         ("exit", M._orig_check_exit, M._fast_check_exit)]
REPS, ROUNDS = 12, 6
print("captured: " + ", ".join(f"{k}={len(v)}" for k, v in CAP.items()))
for name, orig, fast in BENCH:
    samples = CAP[name]
    to = tf = 0.0
    for _ in range(ROUNDS):  # interleave orig/fast each round so thermal drift cancels
        to += _time(orig, samples, REPS)
        tf += _time(fast, samples, REPS)
    speedup = to / tf if tf else 0
    print(f"check_{name:11s}: orig {to:6.3f}s  fast {tf:6.3f}s  -> {speedup:.2f}x  "
          f"({100*(to-tf)/to:+.1f}%)")
