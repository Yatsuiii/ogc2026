"""Kill-gate for assignment multi-start (bet A, corrected diversity source).

Question: does best-of-N over diverse bay-assignments beat what we ALREADY ship
(best-of-{baseline, balanced}) on the dense instances, at FIXED iterations so the
convergence confound the bay-assign memory warned about is removed?

Each candidate assignment is built into a concurrent base via M._assignment_start, then the
SAME engine (capped to OGC_MAX_OUTER outer iterations) optimizes within bays. We compare final
Z1/obj. Isolated: baseline assignment cached, no Gurobi, no wall-clock race (iterations bind).

  ship-floor = min(baseline, balanced)         <- the two assignments the pipeline already runs
  multistart = min(all candidates)             <- what N parallel assignment workers would keep
  PASS iff multistart beats ship-floor by a real margin on the dense class.

Env: INST(38), DIR(dev/instances2), SUB(archive/submissions/submission_v26), BUILD(120), T(600 engine ceiling;
OGC_MAX_OUTER binds first), NPERTURB(4), PFRAC(0.15). Run: python dev/assign_multistart_gate.py
"""
import json
import os
import sys
import time
import random
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
SUB = os.environ.get("SUB", "archive/submissions/submission_v26")
sub = os.path.join(ROOT, SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402
import baseline_greedy as bg  # noqa: E402
from utils import Bay  # noqa: E402

INST = os.environ.get("INST", "38")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances2"))
T = float(os.environ.get("T", "600"))
BUILD = float(os.environ.get("BUILD", "120"))
BASE_T = float(os.environ.get("BASE_T", "90"))
NPERTURB = int(os.environ.get("NPERTURB", "4"))
PFRAC = float(os.environ.get("PFRAC", "0.15"))
prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
bd = prob["blocks"]
w = prob["weights"]
nb = len(prob["bays"])
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bw = M._bay_weights(prob["bays"])


def _ptwl(i):
    return max(int(bd[i]["processing_time"]), 1) * bd[i]["workload"]


def _baseline_bay_of():
    cache = os.path.join(HERE, f".bayof_{INST}.json")
    if os.path.exists(cache):
        return {int(k): v for k, v in json.load(open(cache)).items()}
    with redirect_stdout(StringIO()):
        sol = bg.greedyalgorithm(prob, BASE_T)
    a, _, _, _ = M._parse_solution(prob, sol)
    bo = {bid: info["bay_id"] for bid, info in a.items()}
    json.dump({str(k): v for k, v in bo.items()}, open(cache, "w"))
    return bo


def _least_loaded(order, loadfn):
    load = [0.0] * nb
    bo = {}
    for bid in order:
        j = min(range(nb), key=lambda b: load[b])
        bo[bid] = j
        load[j] += loadfn(bid)
    return bo


def _perturb(base_bo, frac, seed):
    """Reassign a `frac` share of blocks each to a random DIFFERENT bay (seeded).
    Feasibility is gated downstream by _assignment_start, so an impossible bay just
    falls back -- the point is to inject assignment diversity around the baseline."""
    rng = random.Random(seed)
    bo = dict(base_bo)
    bids = list(bo.keys())
    for bid in rng.sample(bids, int(len(bids) * frac)):
        bo[bid] = (bo[bid] + rng.randrange(1, nb)) % nb if nb > 1 else bo[bid]
    return bo


_by_due = sorted(range(len(bd)), key=lambda i: bd[i]["due_date"])
_by_rel = sorted(range(len(bd)), key=lambda i: bd[i]["release_time"])
_base = _baseline_bay_of()

CANDS = {
    "baseline(ship)":         _base,
    "balanced(ship)":         M._balanced_bay_of(bd, nb),
    "edd+leastcount":         _least_loaded(_by_due, lambda i: 1.0),
    "edd+leastload(pt*wl)":   _least_loaded(_by_due, _ptwl),
    "rel+leastload(pt*wl)":   _least_loaded(_by_rel, _ptwl),
}
for s in range(1, NPERTURB + 1):
    CANDS[f"perturb(f{PFRAC},s{s})"] = _perturb(_base, PFRAC, s)


def _eval(bo):
    with redirect_stdout(StringIO()):
        st = M._assignment_start(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                 bo, time.monotonic() + BUILD)
        if st is None:
            return None
        a, bp, bs, bl = st
        r0 = utils.check_feasibility(prob, {"operations": M._build_operations(a)})
        if not r0["feasible"]:
            return {"obj1": float("inf"), "objective": float("inf"), "feasible": False}
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], time.monotonic() + T)
        return utils.check_feasibility(prob, sol)


print(f"=== assign multistart gate prob_{INST} ({len(bd)} blocks, {nb} bays) "
      f"MAX_OUTER={os.environ.get('OGC_MAX_OUTER','0')} build={BUILD:.0f}s ===", flush=True)
results = {}
for name, bo in CANDS.items():
    try:
        r = _eval(bo)
    except Exception as e:  # noqa: BLE001 -- one bad candidate shouldn't kill the sweep
        print(f"  {name:22s}: ERROR {type(e).__name__}: {e}", flush=True)
        continue
    if r is None:
        print(f"  {name:22s}: build timeout", flush=True)
        continue
    results[name] = r["objective"]
    print(f"  {name:22s}: Z1={r['obj1']:>12.0f}  obj={r['objective']:>14.0f}", flush=True)

if "baseline(ship)" in results and "balanced(ship)" in results:
    floor = min(results["baseline(ship)"], results["balanced(ship)"])
    multistart = min(results.values())
    gain = 100.0 * (floor - multistart) / floor if floor else 0.0
    best = min(results, key=results.get)
    print(f"  --- ship-floor(base,balanced)={floor:.0f}  multistart(all {len(results)})={multistart:.0f} "
          f"[{best}]  GAIN={gain:+.2f}% ---", flush=True)
