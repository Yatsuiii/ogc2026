"""Run with the active project Python (`python dev/check_c.py`).

Validates the compiled _fastgeom.overlaps against (a) the pure-Python fast_overlap (must be bit-identical
-- same algorithm) and (b) the saved shapely verdicts (must have ZERO under-reports, the only unsafe
direction). Then measures the C-vs-pure-Python speedup. Pure-Python is already validated shapely-
conservative (dev/verify_geom19.py), so C == pure-Python => C inherits that safety. Needs /tmp/ogc_pairs.json
from a prior `python dev/overlap_check.py` run (py3.14, which has shapely).
"""
import importlib.util
import json
import os
import sys
import sysconfig
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fast_overlap as fo  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "_fastgeom", os.path.join(HERE, f"_fastgeom{sysconfig.get_config_var('EXT_SUFFIX')}"))
fg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fg)

pairs = json.load(open("/tmp/ogc_pairs.json"))
cp_mis = cs_under = cs_over = 0
for A, B, s in pairs:
    c = fg.overlaps(A, B)
    p = fo.overlaps(A, B)
    if c != p:
        cp_mis += 1
    if c != bool(s):
        if s and not c:
            cs_under += 1
        else:
            cs_over += 1
print(f"pairs={len(pairs)}")
print(f"  C vs pure-Python mismatches: {cp_mis}  (must be 0 -> C is a faithful port)")
print(f"  C vs shapely UNDER-reports : {cs_under}  (MUST be 0 -> safe, never misses a real overlap)")
print(f"  C vs shapely over-reports  : {cs_over}  (harmless: filter+confirm design discards these)")


def _t(fn):
    s = time.perf_counter()
    for _ in range(5):
        for A, B, _v in pairs:
            fn(A, B)
    return time.perf_counter() - s


tc = _t(fg.overlaps)
tp = _t(fo.overlaps)
print(f"speed over {len(pairs)} pairs x5: C {tc:.3f}s  pure-Python {tp:.3f}s  -> "
      f"C is {tp/tc:.1f}x faster than pure-Python")
