"""Hunt the fastslot trajectory drift: hold baseline + iteration count fixed, swap ONLY
the engine slot implementation, and see which variant reproduces the pure-Python trajectory.

Everything is held constant (same C baseline start state, same OGC_MAX_OUTER, same engine)
except bg._find_earliest_slot, which we swap between:
  C        = the shipped C wrapper (returns llround INTS)
  C+float  = same C, but cast the return to float (matches Python's type)
  Python   = the pure-Python _find_earliest_slot (the v24 reference trajectory)

If C != Python and C+float == Python -> the int/float RETURN TYPE is the drift.
If C+float still != Python -> drift is elsewhere (contains_block pre-check / geom packing).
"""
import contextlib
import io
import os
import sys
import time

os.environ.setdefault("OGC_MAX_OUTER", "50")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "..", "archive/submissions/submission_v29"))

from ogc_lib import load  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
bg = M.bg
check = M.check_feasibility

_RAW_C = bg._find_earliest_slot          # the C wrapper (patched at import)
_PY = M._py_find_earliest_slot           # saved pure-Python slot


def _c_float(new_blk, bay, placed, sched, r_time, proc):
    r = _RAW_C(new_blk, bay, placed, sched, r_time, proc)
    if r and r[0] is not None:
        return float(r[0]), float(r[1])
    return r


def _engine_z1(prob, bays, bd, bw, w, slot_fn, base):
    bg._find_earliest_slot = slot_fn
    asg, bp, bs, bl = M._parse_solution(prob, base)
    with contextlib.redirect_stdout(io.StringIO()):
        r0 = check(prob, {"operations": M._build_operations(asg)})
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w[0], w[1], w[2],
                                       asg, bp, bs, bl, r0["objective"],
                                       time.monotonic() + 300)
        r = check(prob, sol)
    return r["obj1"], r["feasible"]


def run(name):
    prob = load(name)
    w = (prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"])
    bays = [M.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    bd = prob["blocks"]
    with contextlib.redirect_stdout(io.StringIO()):
        base = bg.greedyalgorithm(prob, 15.0)   # one fixed C-baseline start for all variants
    zc, fc = _engine_z1(prob, bays, bd, bw, w, _RAW_C, base)
    zf, ff = _engine_z1(prob, bays, bd, bw, w, _c_float, base)
    zp, fp = _engine_z1(prob, bays, bd, bw, w, _PY, base)
    match_f = "C+float==Py" if abs(zf - zp) < 1e-6 else "C+float!=Py"
    match_c = "C==Py" if abs(zc - zp) < 1e-6 else "C!=Py"
    print(f"{name:9s} C={zc:.0f}({fc}) C+float={zf:.0f}({ff}) Python={zp:.0f}({fp})  "
          f"[{match_c}, {match_f}]")


if __name__ == "__main__":
    for nm in (sys.argv[1].split(",") if len(sys.argv) > 1 else ["prob_38"]):
        run(nm)
