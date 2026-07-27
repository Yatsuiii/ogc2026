"""Honest bay-assignment probe: does any bay_of beat the BASELINE's assignment on engine-final Z1?

ab_assign.py only compared balanced vs a trivial strawman (dump-in-bay-0), proving the obvious.
Here the reference is the actual baseline assignment (what ships, minus server Gurobi). Each bay_of
is built into a realistic concurrent state via M._assignment_start (restrict_bay), then the SAME
engine budget optimizes within bays; we compare final Z1. Isolated (no baseline overrun in the
loop -- baseline runs once, cached; no Gurobi), and the assignment effect (14-69% class) dwarfs the
wall-clock noise. Env: INST(38), DIR(dev/instances2), T(engine secs, 30), BUILD(40).

Run: python dev/assign_probe.py
"""
import json, os, sys, time, importlib.util
from io import StringIO
from contextlib import redirect_stdout

sub = "archive/submissions/submission_v16"; sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils
import baseline_greedy as bg
from utils import Bay

INST = os.environ.get("INST", "38")
DIR = os.environ.get("DIR", "dev/instances2")
T = float(os.environ.get("T", "25"))
BUILD = float(os.environ.get("BUILD", "30"))
BASE_T = float(os.environ.get("BASE_T", "90"))
prob = json.load(open(f"{DIR}/prob_{INST}.json"))
bd = prob["blocks"]; w = prob["weights"]; nb = len(prob["bays"])
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bw = M._bay_weights(prob["bays"])


def _ptwl(i):
    return max(int(bd[i]["processing_time"]), 1) * bd[i]["workload"]


def _baseline_bay_of():
    cache = f"dev/.bayof_{INST}.json"
    if os.path.exists(cache):
        return {int(k): v for k, v in json.load(open(cache)).items()}
    t = time.monotonic()
    print(f"  building baseline assignment (budget {BASE_T:.0f}s)...", flush=True)
    with redirect_stdout(StringIO()):
        sol = bg.greedyalgorithm(prob, BASE_T)
    a, _, _, _ = M._parse_solution(prob, sol)
    bo = {bid: info["bay_id"] for bid, info in a.items()}
    json.dump({str(k): v for k, v in bo.items()}, open(cache, "w"))
    print(f"  baseline built in {time.monotonic()-t:.0f}s, cached.", flush=True)
    return bo


def _least_loaded(order, loadfn):
    """Assign blocks in the given order, each to the least-loaded bay (load accrued by loadfn)."""
    load = [0.0] * nb
    bo = {}
    for bid in order:
        j = min(range(nb), key=lambda b: load[b])
        bo[bid] = j
        load[j] += loadfn(bid)
    return bo


_by_due = sorted(range(len(bd)), key=lambda i: bd[i]["due_date"])
_by_rel = sorted(range(len(bd)), key=lambda i: bd[i]["release_time"])

CANDS = {
    "baseline(ref)":          _baseline_bay_of(),
    "balanced(area*wl,rel)":  M._balanced_bay_of(bd, nb),
    "edd+leastcount":         _least_loaded(_by_due, lambda i: 1.0),
    "edd+leastload(pt*wl)":   _least_loaded(_by_due, _ptwl),
    "rel+leastload(pt*wl)":   _least_loaded(_by_rel, _ptwl),
}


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


print(f"=== assign probe prob_{INST} ({len(bd)} blocks, {nb} bays)  build={BUILD}s engine={T}s ===",
      flush=True)
ref = None
for name, bo in CANDS.items():
    print(f"  running {name}...", flush=True)
    try:
        r = _eval(bo)
    except Exception as e:  # noqa: BLE001 -- one bad candidate shouldn't kill the sweep
        print(f"  {name:24s}: ERROR {type(e).__name__}: {e}", flush=True)
        continue
    if r is None:
        print(f"  {name:24s}: build timeout", flush=True)
        continue
    z1 = r["obj1"]
    if ref is None:
        ref = z1
    tag = "" if ref in (0, None) else f"  ({100*(z1-ref)/ref:+.1f}% vs baseline)"
    print(f"  {name:24s}: Z1={z1:>12.0f}  obj={r['objective']:>14.0f}{tag}", flush=True)
