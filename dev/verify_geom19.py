"""Prove v19's custom-geometry check_collisions/entry/exit are BYTE-IDENTICAL to the utils originals
over real engine traffic. Because _xover confirms every positive with shapely, the ONLY way they can
differ is if the custom filter UNDER-reports (skips a real overlap) -- the one dangerous direction. So
0 mismatches here = no under-reports = safe + byte-identical. Run: python dev/verify_geom19.py
"""
import glob
import json
import os
import sys
import time
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sub = os.path.join(HERE, "..", os.environ.get("SUB", "archive/submissions/submission_v19"))
sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils  # noqa: E402
import baseline_greedy as bg  # noqa: E402
from utils import Bay  # noqa: E402

print(f"SUB={os.environ.get('SUB', 'archive/submissions/submission_v19')}  compiled-overlap loaded: "
      f"{getattr(M, '_compiled_overlap', 'n/a') is not None}", flush=True)

STATE = {n: {"calls": 0, "mismatch": 0, "ex": []} for n in ("collisions", "entry", "exit")}


def _sig_obs(res):
    return tuple((o.existing_block.block_id, o.new_layer, o.exist_layer) for o in res)


def _sig_col(res):
    return tuple((r.block_a.block_id, r.block_b.block_id, r.layer_index) for r in res)


def _wrap(name, fast, orig, sigfn):
    st = STATE[name]

    def checked(*args, **kw):
        rf = fast(*args, **kw)
        ro = orig(*args, **kw)
        st["calls"] += 1
        if sigfn(rf) != sigfn(ro):
            st["mismatch"] += 1
            if len(st["ex"]) < 5:
                st["ex"].append((sigfn(rf), sigfn(ro)))
        return rf
    return checked


_wc = _wrap("collisions", M._fast_collisions, M._g_orig_collisions, _sig_col)
_we = _wrap("entry", M._fast_entry, M._g_orig_entry, _sig_obs)
_wx = _wrap("exit", M._fast_exit, M._g_orig_exit, _sig_obs)
for _ns in (M, bg):
    _ns.check_collisions = _wc
    _ns.check_entry = _we
    _ns.check_exit = _wx


def run_instance(path, budget):
    prob = json.load(open(path))
    bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
    M._MAX_CANDIDATES_PER_ORIENT = 16
    triv = M._trivial_feasible(prob)
    a, bp, bs, bl = M._parse_solution(prob, triv)
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, triv)
        M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                              a, bp, bs, bl, r0["objective"], time.monotonic() + budget)


insts = sorted(glob.glob(os.path.join(HERE, "instances2", "prob_*.json")))
pick = [p for p in insts if any(p.endswith(f"prob_{n}.json") for n in (38, 40, 31, 26, 21))]
for p in pick or insts[:5]:
    run_instance(p, 10)
    print(f"ran {os.path.basename(p)}", flush=True)

print("\n=== v19 custom-geometry byte-identity over real engine traffic ===")
tc = tm = 0
for name, st in STATE.items():
    tc += st["calls"]; tm += st["mismatch"]
    print(f"check_{name:11s}: {st['calls']:>9,} calls   {st['mismatch']} mismatches")
    for rf, ro in st["ex"]:
        print(f"    FAST {rf}  !=  ORIG {ro}")
print(f"\nTOTAL: {tc:,} calls, {tm} mismatches -> "
      f"{'BYTE-IDENTICAL (no under-reports, safe)' if tm == 0 else 'UNDER-REPORTS!! unsafe'}")
