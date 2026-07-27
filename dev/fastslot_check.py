"""Identity + timing validation of _fastslot.find_slot vs bg._find_earliest_slot.

MODE=shadow (default): wrap bg._find_earliest_slot so EVERY real engine call runs BOTH
implementations and compares results; report call count + mismatches (must be 0).
MODE=c / MODE=py: run pure C / pure Python for a timing A/B at identical fixed workload
(OGC_MAX_OUTER makes the engine iteration-deterministic, so both modes do the same work
when results are identical).

Env: SUB (archive/submissions/submission_v27), INST (31), T (20), MODE, OGC_MAX_OUTER (2).
"""
import importlib.util
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("OGC_MAX_OUTER", "2")
os.environ.setdefault("OGC_MAX_RESTARTS", "0")

SUB = os.environ.get("SUB", "archive/submissions/submission_v27")
sub = os.path.join(HERE, "..", SUB)
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["myalgorithm"] = M
with redirect_stdout(StringIO()):
    spec.loader.exec_module(M)
import utils  # noqa: E402
from utils import Bay  # noqa: E402

fs_spec = importlib.util.spec_from_file_location(
    "_fastslot", os.path.join(HERE, f"_fastslot.cpython-{sys.version_info.major}{sys.version_info.minor}-x86_64-linux-gnu.so"))
fs = importlib.util.module_from_spec(fs_spec)
fs_spec.loader.exec_module(fs)

bg = M.bg
_py_slot = bg._find_earliest_slot

stats = {"calls": 0, "c_used": 0, "mismatch": 0, "fallback": 0}


def _pack_of(blk):
    p = blk.__dict__.get("_cslot")
    if p is None:
        p = fs.pack(blk.layers_at_pos())
        blk._cslot = p
    return p


def _c_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc):
    """C path with the same outer semantics; falls back to Python on boundary/size."""
    if not bay.contains_block(new_blk):
        return None, None  # every candidate would hit the boundary obstruction
    try:
        out = fs.find_slot([_pack_of(b) for b in placed_in_bay],
                           [(float(a), float(e)) for a, e in schedule_in_bay],
                           _pack_of(new_blk), float(r_time), float(proc))
    except ValueError:
        stats["fallback"] += 1
        return _py_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
    stats["c_used"] += 1
    if out is None:
        return None, None
    return out


def _shadow_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc):
    stats["calls"] += 1
    py = _py_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
    c = _c_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
    pe, px = py
    ce, cx = c
    same = ((pe is None and ce is None) or
            (pe is not None and ce is not None and float(pe) == float(ce)
             and float(px) == float(cx)))
    if not same:
        stats["mismatch"] += 1
        if stats["mismatch"] <= 5:
            print(f"MISMATCH #{stats['mismatch']}: py={py} c={c} "
                  f"r={r_time} proc={proc} n_placed={len(placed_in_bay)} "
                  f"scheds={sorted(set(e for _, e in schedule_in_bay))[:8]}",
                  file=sys.stderr, flush=True)
        if stats["mismatch"] == 1:
            import pickle
            py2 = _py_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc)
            # manual stage-2 replay at the entry python accepted (if any)
            s2_live = None
            if py[0] is not None:
                pe = [b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
                      if a <= py[0] < e]
                s2_live = bool(M.check_entry(bay, pe, new_blk, fast=True))
            print(f"DETERMINISM: py1={py} py2={py2} s2_live_at_py_entry={s2_live} "
                  f"slotfn={_py_slot.__module__}.{_py_slot.__name__}",
                  file=sys.stderr, flush=True)
            with open("/tmp/mismatch_case.pkl", "wb") as f:
                pickle.dump({
                    "new_id": new_blk.block_id,
                    "placed_ids": [b.block_id for b in placed_in_bay],
                    "new_layers": new_blk.layers_at_pos(),
                    "new_bbox": new_blk.bounding_rect(),
                    "placed_layers": [b.layers_at_pos() for b in placed_in_bay],
                    "placed_bboxes": [b.bounding_rect() for b in placed_in_bay],
                    "scheds": list(schedule_in_bay),
                    "r_time": r_time, "proc": proc,
                    "bay_w": bay.width, "bay_h": bay.height,
                    "py": py, "c": c,
                }, f)
    return py


def main():
    mode = os.environ.get("MODE", "shadow")
    inst = os.environ.get("INST", "31")
    tl = float(os.environ.get("T", "20"))
    path = os.path.join(HERE, "instances2" if int(inst) > 20 else "training_instances/train",
                        f"prob_{inst}.json")
    prob = json.load(open(path))
    w = prob["weights"]
    bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]

    if mode == "shadow":
        bg._find_earliest_slot = _shadow_slot
    elif mode == "c":
        bg._find_earliest_slot = _c_slot

    triv = M._trivial_feasible(prob)
    a, bp, bs, bl = M._parse_solution(prob, triv)
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, triv)
        t0 = time.monotonic()
        sol, _ = M._reinsertion_engine(prob, bays, prob["blocks"], bw,
                                       w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], t0 + tl)
        dt = time.monotonic() - t0
        rc = utils.check_feasibility(prob, sol)
    print(f"MODE={mode} INST={inst} T={tl} OUTER={os.environ['OGC_MAX_OUTER']}: "
          f"engine {dt:.1f}s feasible={rc['feasible']} obj={rc.get('objective')} "
          f"Z1={rc.get('obj1')}")
    if mode == "shadow":
        print(f"calls={stats['calls']} c_used={stats['c_used']} "
              f"fallback={stats['fallback']} MISMATCHES={stats['mismatch']}")


if __name__ == "__main__":
    main()
