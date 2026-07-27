"""Shadow test for the C batch scan: at every _scan_candidates call run the classic
scan (drives the run) and, where the virtual/cbatch gate opens, the C batch scan --
compare (best_score, best_assign) exactly.

Usage: PYTHONHASHSEED=0 python3 shadow_cscan.py <sub_dir> <instance> <T>
"""
import sys, os, json, io, contextlib

sub, inst, T = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as M

calls = [0, 0, 0]   # total, cbatch-covered, mismatched

def spy(candidates, bid, blk_data, j, oi, bb, bay, placed_j, sched_j,
        r_time, proc, due, workload, pref_penalty, bay_loads, bay_weights,
        w1, w2, w3, best_score, best_assign):
    calls[0] += 1
    cl = M._scan_classic(candidates, bid, blk_data, j, oi, bay, placed_j, sched_j,
                         r_time, proc, due, workload, pref_penalty, bay_loads,
                         bay_weights, w1, w2, w3, best_score, best_assign)
    base = (M._base_pack(bid, blk_data, oi)
            if (M._fs_scan is not None
                and M.bg._find_earliest_slot is M._c_find_earliest_slot) else None)
    if base is not None:
        calls[1] += 1
        try:
            packed_j = [b._cslot for b in placed_j]
        except AttributeError:
            packed_j = [M._cslot_pack(b) for b in placed_j]
        cb = M._scan_cbatch(candidates, base, packed_j, bid, blk_data, j, oi, bb,
                            bay, placed_j, sched_j, r_time, proc, due, workload,
                            pref_penalty, bay_loads, bay_weights, w1, w2, w3,
                            best_score, best_assign)
        same = (cl[0] == cb[0] and type(cl[0]) is type(cb[0]) and cl[1] == cb[1])
        if not same:
            calls[2] += 1
            if calls[2] <= 3:
                print(f"MISMATCH #{calls[2]} bid={bid} j={j} oi={oi}", file=sys.stderr)
                print(f"  classic: {cl}\n  cbatch : {cb}", file=sys.stderr)
    return cl

M._scan_candidates = spy

prob = json.load(open(inst))
with contextlib.redirect_stdout(io.StringIO()):
    sol = M.algorithm(prob, T)
    rc = M.check_feasibility(prob, sol)
print(f"{os.path.basename(inst)}: calls={calls[0]} cbatch-covered={calls[1]} "
      f"mismatches={calls[2]} feasible={rc['feasible']} obj={rc['objective']:.1f}")
