"""Prove the v18 per-layer-prefiltered check_collisions/check_entry/check_exit are BYTE-IDENTICAL
to the utils originals, over real engine traffic.

For every geometry call the engine makes during a real reinsertion run, we compute BOTH the fast
replica (M._fast_*) and the captured original (M._orig_*) with the same args and assert their
result signatures match exactly (same obstruction/collision records, same order -> same fast-mode
verdict). check_* are read-only, so calling both is side-effect-free. This is a deterministic
equivalence test, immune to the thermal/overrun noise that invalidates our quality A/Bs.

Run: python dev/verify_geom.py
"""
import glob, json, sys, time, importlib.util
from io import StringIO
from contextlib import redirect_stdout

sub = "archive/submissions/submission_v18"; sys.path.insert(0, sub)
spec = importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils
from utils import Bay
import baseline_greedy as bg

STATE = {n: {"calls": 0, "mismatch": 0, "ex": []} for n in ("collisions", "entry", "exit")}


def _sig_obs(res):
    return tuple((o.existing_block.block_id, o.new_layer, o.exist_layer) for o in res)


def _sig_col(res):
    return tuple((r.block_a.block_id, r.block_b.block_id, r.layer_index) for r in res)


def _wrap(name, fast, orig, sigfn):
    """Return a checker that runs fast+orig, records any signature mismatch, returns the fast result."""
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


# install comparing wrappers on every namespace the engine reaches
_wcol = _wrap("collisions", M._fast_check_collisions, M._orig_check_collisions, _sig_col)
_went = _wrap("entry", M._fast_check_entry, M._orig_check_entry, _sig_obs)
_wext = _wrap("exit", M._fast_check_exit, M._orig_check_exit, _sig_obs)
for _ns in (M, bg):
    _ns.check_collisions = _wcol
    _ns.check_entry = _went
    _ns.check_exit = _wext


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


insts = sorted(glob.glob("dev/instances2/prob_*.json"))
pick = [p for p in insts if any(p.endswith(f"prob_{n}.json") for n in (38, 40, 31, 21, 26))]
pick = pick or insts[:5]
for p in pick:
    run_instance(p, 10)
    print(f"ran {p.split('/')[-1]}")

print("\n=== byte-identity over real engine traffic ===")
total_calls = total_mis = 0
for name, st in STATE.items():
    total_calls += st["calls"]; total_mis += st["mismatch"]
    print(f"check_{name:11s}: {st['calls']:>9,} calls   {st['mismatch']} mismatches")
    for rf, ro in st["ex"]:
        print(f"    FAST {rf}  !=  ORIG {ro}")
print(f"\nTOTAL: {total_calls:,} calls, {total_mis} mismatches "
      f"-> {'BYTE-IDENTICAL' if total_mis == 0 else 'DIVERGENCE!!!'}")
