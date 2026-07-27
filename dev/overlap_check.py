"""Go/no-go for the custom-geometry lever. Captures the real polygon pairs that shapely checks
during an engine run (with shapely's positive-area verdict), then reports:
  (1) DISAGREEMENT rate: how often fast_overlap.overlaps() differs from shapely (must be ~0, or
      driveable to 0 with a shapely fallback on the disagreeing float-edge cases);
  (2) SPEED: custom vs shapely per-pair, interleaved to cancel thermal drift.
Both must pass for the rewrite to be worth weeks. Run: python dev/overlap_check.py
"""
import json
import os
import sys
import time
import importlib.util
from io import StringIO
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sub = os.path.join(HERE, "..", "archive/submissions/submission_v16")
sys.path.insert(0, sub)
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(sub, "myalgorithm.py"))
M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M; spec.loader.exec_module(M)
import utils  # noqa: E402
import baseline_greedy as bg  # noqa: E402
import fast_overlap as fo  # noqa: E402
from utils import Bay, _poly_from_verts, _bb_overlap  # noqa: E402

INST = os.environ.get("INST", "38")
PAIRS = []
LIMIT = 60000


def _shapely_overlap(pa, pb):
    try:
        inter = pa.intersection(pb)
    except Exception:  # noqa: BLE001
        return False
    return (not inter.is_empty) and inter.area > 0


def _rec_collisions(bay, blocks, layer_indices=None):
    """Instrumented check_collisions: records (verts_a, verts_b, shapely_verdict) per layer pair."""
    n = len(blocks)
    bboxes = [b.bounding_rect() for b in blocks]
    layers = [b.layers_at_pos() for b in blocks]
    for i in range(n):
        for j in range(i + 1, n):
            if not _bb_overlap(bboxes[i], bboxes[j]):
                continue
            for k in range(min(len(layers[i]), len(layers[j]))):
                pa, pb = _poly_from_verts(layers[i][k]), _poly_from_verts(layers[j][k])
                if pa is not None and pb is not None and len(PAIRS) < LIMIT:
                    PAIRS.append((layers[i][k], layers[j][k], _shapely_overlap(pa, pb)))
    return []


def _capture():
    prob = json.load(open(os.path.join(HERE, "instances2", f"prob_{INST}.json")))
    bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    M._MAX_CANDIDATES_PER_ORIENT = 16
    for ns in (M, bg):
        ns.check_collisions = _rec_collisions
    triv = M._trivial_feasible(prob)
    a, bp, bs, bl = M._parse_solution(prob, triv)
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, triv)
        M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                              a, bp, bs, bl, r0["objective"], time.monotonic() + 20)


def main():
    _capture()
    n = len(PAIRS)
    ntrue = sum(1 for _, _, v in PAIRS if v)
    print(f"captured {n} real layer-pairs from prob_{INST} engine run ({ntrue} overlapping, {n-ntrue} not)")

    dis = [(A, B, vs) for A, B, vs in PAIRS if fo.overlaps(A, B) != vs]
    print(f"DISAGREEMENTS vs shapely: {len(dis)}  ({100*len(dis)/max(n,1):.3f}%)")
    for A, B, vs in dis[:4]:
        print(f"    shapely={vs} custom={not vs}  A={A}  B={B}")

    polys = [(_poly_from_verts(A), _poly_from_verts(B), A, B) for A, B, _ in PAIRS]
    ts = tf = 0.0
    for _ in range(5):
        t = time.perf_counter()
        for pa, pb, _A, _B in polys:
            _shapely_overlap(pa, pb)
        ts += time.perf_counter() - t
        t = time.perf_counter()
        for _pa, _pb, A, B in polys:
            fo.overlaps(A, B)
        tf += time.perf_counter() - t
    faster = "FASTER" if tf < ts else "SLOWER"
    print(f"SPEED over {n} pairs x5: shapely(prebuilt polys) {ts:.3f}s  custom {tf:.3f}s  "
          f"-> {ts/tf:.2f}x  ({faster})")
    print("  note: custom works on raw verts -> also skips _poly_from_verts (5.3s/40s in profile); "
          "shapely timing here EXCLUDES poly construction, so it is the conservative comparison.")
    json.dump([[A, B, int(v)] for A, B, v in PAIRS], open("/tmp/ogc_pairs.json", "w"))
    print(f"  saved {len(PAIRS)} pairs+verdicts -> /tmp/ogc_pairs.json (for py3.12 C-extension check)")


if __name__ == "__main__":
    main()
