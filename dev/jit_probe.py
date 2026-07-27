"""JIT-entry construction kill-gate: does delayed entry beat earliest entry on dense instances?

Mechanism under test: the pipeline's constructor enters every block at the earliest feasible
time, which maximizes how long blocks coexist in a bay. Z1 is 100% congestion-induced
(research 2026-06-27: slack >= 0 for every block), and tardiness is crane-bound, so
co-presence IS the cause of all tardiness. A just-in-time constructor instead targets entry
near due - proc via a VIRTUAL release time: the slot search runs from
    jit_r = max(release, release + alpha * ((due - proc - margin) - release))
so any entry it finds is still release-feasible (entry >= jit_r >= release). If the JIT
search lands tardy (bay busy at the target), retry from the true release and keep the
earlier-exit result, so a JIT block is never worse than its earliest fallback.

A/B protocol, identical machinery except construction:
  A: _ordered_start(EDD order) -> engine settle T seconds -> full check
  B: _jit_start   (due-proc order, virtual release) -> engine settle T -> full check

Read: B < A by a real margin on any dense instance -> the temporal axis is alive ->
integrate as a Phase-4 keep-best restart variant and run the full-40 gate. B >= A
everywhere -> the axis is dead at construction level; report and stop.

Env: INST (comma list, default 26,38,40), DIR (instances2), SUB (archive/submissions/submission_v61),
     T (engine settle seconds, 120), ALPHA (1.0), MARGIN (2.0).
Run: python dev/jit_probe.py
"""
import json
import os
import sys
import time
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
INSTS = os.environ.get("INST", "26,38,40").split(",")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances2"))
SUB = os.environ.get("SUB", "archive/submissions/submission_v61")
T = float(os.environ.get("T", "120"))
ALPHA = float(os.environ.get("ALPHA", "1.0"))
MARGIN = float(os.environ.get("MARGIN", "2.0"))

sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
spec.loader.exec_module(M)
import utils  # noqa: E402
from utils import Bay  # noqa: E402


def _jit_start(prob, bays, bd, bw, w1, w2, w3, deadline):
    """_ordered_start twin with a per-block virtual release aimed at due - proc.

    Placement order is by JIT target (due - proc) so blocks are inserted in the order
    their entries should occur. release_time is mutated only around the slot search and
    always restored; every downstream check reads the true release, and entry >= jit_r
    >= release keeps release-feasibility.
    """
    n_bays = len(bays)
    bay_placed = [[] for _ in range(n_bays)]
    bay_schedule = [[] for _ in range(n_bays)]
    bay_loads = [0.0] * n_bays
    assignments = {}
    order = sorted(range(len(bd)),
                   key=lambda i: (bd[i]["due_date"] - bd[i]["processing_time"],
                                  bd[i]["due_date"]))
    for bid in order:
        if time.monotonic() >= deadline:
            return None
        blk = bd[bid]
        r0 = blk["release_time"]
        target = blk["due_date"] - blk["processing_time"] - MARGIN
        jit_r = max(r0, r0 + ALPHA * (target - r0))
        a = None
        if jit_r > r0:
            blk["release_time"] = jit_r
            try:
                a = M._try_place_block(bid, prob, bays, bay_placed, bay_schedule,
                                       bay_loads, bw, w1, w2, w3)
            finally:
                blk["release_time"] = r0
            if a is not None and a["exit"] > blk["due_date"]:
                a = None  # JIT landed tardy: fall through to the earliest search
        if a is None:
            a = M._try_place_block(bid, prob, bays, bay_placed, bay_schedule,
                                   bay_loads, bw, w1, w2, w3)
        if a is None or not M._incr_feasible_insert(prob, bays, assignments, bid, a):
            a = M._force_place_assign(bid, prob, bays, bay_schedule)
        M._insert_block(a, bay_placed, bay_schedule, bay_loads, bd, assignments)
    return assignments, bay_placed, bay_schedule, bay_loads


def _settle(prob, bays, bd, bw, w1, w2, w3, state, budget):
    a, bp, bs, bl = state
    r0 = utils.check_feasibility(prob, {"operations": M._build_operations(a)})
    if not r0["feasible"]:
        return None, r0
    with redirect_stdout(StringIO()):
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w1, w2, w3,
                                       a, bp, bs, bl, r0["objective"],
                                       time.monotonic() + budget)
    return utils.check_feasibility(prob, sol), r0


for inst in INSTS:
    prob = json.load(open(os.path.join(DIR, f"prob_{inst}.json")))
    bd = prob["blocks"]
    w = prob["weights"]
    w1, w2, w3 = w["w1"], w["w2"], w["w3"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    M._base_packs.clear()
    M._blk_memo.clear()

    dl = time.monotonic() + 120
    with redirect_stdout(StringIO()):
        sa = M._ordered_start(prob, bays, bd, bw, w1, w2, w3, M._order_edd(bd), dl)
        sb = _jit_start(prob, bays, bd, bw, w1, w2, w3, dl + 120)

    print(f"=== prob_{inst}: {len(bd)} blocks, {len(bays)} bays "
          f"(alpha={ALPHA}, margin={MARGIN}, settle={T:.0f}s) ===", flush=True)
    for name, state in (("A earliest", sa), ("B jit     ", sb)):
        if state is None:
            print(f"  {name}: construction timed out", flush=True)
            continue
        rc, r0 = _settle(prob, bays, bd, bw, w1, w2, w3, state, T)
        if rc is None:
            print(f"  {name}: raw construct INFEASIBLE", flush=True)
            continue
        print(f"  {name}: raw obj={r0['objective']:.0f} (Z1={r0['obj1']:.0f})  ->  "
              f"settled obj={rc['objective']:.0f} "
              f"(Z1={rc['obj1']:.0f} Z2={rc['obj2']:.0f} Z3={rc['obj3']:.0f})", flush=True)
