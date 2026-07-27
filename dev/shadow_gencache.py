"""Shadow test for the candidate-generation cache (_cached_gen_candidates): at every
call, compare the cache's answer against a fresh uncached _gen_candidates call on the
same inputs. Any mismatch means a stale-cache bug (wrong bay-epoch key).

Usage: PYTHONHASHSEED=0 python3 shadow_gencache.py <sub_dir> <instance> <T>
"""
import sys, os, json, io, contextlib

sub, inst, T = sys.argv[1], sys.argv[2], float(sys.argv[3])
sys.path.insert(0, os.path.abspath(sub))
import _v95_core as M

calls = [0, 0]  # total, mismatched
real_cached = M._cached_gen_candidates


def spy(j, bay, bay_placed_j, placed_aabbs_j, bb):
    calls[0] += 1
    cached_result = real_cached(j, bay, bay_placed_j, placed_aabbs_j, bb)
    fresh_result = M._gen_candidates(bay, bay_placed_j, placed_aabbs_j, bb)
    if cached_result != fresh_result:
        calls[1] += 1
        if calls[1] <= 3:
            print(f"MISMATCH #{calls[1]} j={j} bb={bb}", file=sys.stderr)
            print(f"  cached: {cached_result}\n  fresh : {fresh_result}", file=sys.stderr)
    return cached_result


M._cached_gen_candidates = spy

import myalgorithm as top  # noqa: E402

prob = json.load(open(inst))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sol = top.algorithm(prob, T)
    rc = top.check_feasibility(prob, sol)

print(f"{os.path.basename(inst)}: calls={calls[0]} mismatches={calls[1]} "
      f"feasible={rc['feasible']} obj={rc.get('objective')}")
if calls[1] > 0:
    sys.exit(1)
