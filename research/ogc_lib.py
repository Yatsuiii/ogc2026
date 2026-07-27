"""
ogc_lib.py -- shared loaders + feature extraction for the OGC 2026 research.

Single source of truth so every analysis script sees the same instance set and
the same feature definitions. No solver logic here; pure problem-structure.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def instance_path(name: str) -> str:
    """Canonical path for prob_<k>. 1-20 live in train/, 21-40 in instances2/."""
    k = int(name.split("_")[1])
    if k <= 20:
        return os.path.join(ROOT, "dev", "training_instances", "train", f"prob_{k}.json")
    return os.path.join(ROOT, "dev", "instances2", f"prob_{k}.json")


def all_instance_names() -> list[str]:
    return [f"prob_{k}" for k in range(1, 41)]


@lru_cache(maxsize=64)
def load(name: str) -> dict:
    with open(instance_path(name)) as f:
        d = json.load(f)
    d["name"] = name
    return d


# ---------------------------------------------------------------------------
# Geometry helpers (polygon area / bbox without building shapely objects)
# ---------------------------------------------------------------------------

def poly_area(verts: list) -> float:
    """Shoelace absolute area of a vertex ring."""
    n = len(verts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = verts[i]
        x2, y2 = verts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def verts_bbox(verts: list) -> tuple[float, float, float, float]:
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    return min(xs), min(ys), max(xs), max(ys)


def orient_geom(orient: dict) -> dict:
    """Geometry summary for one orientation entry {orientation, layers}."""
    layers = [l for l in orient["layers"] if l]
    n_layers = len(layers)
    layer_areas = [poly_area(l) for l in layers]
    all_v = [v for l in layers for v in l]
    bx0, by0, bx1, by1 = verts_bbox(all_v)
    bw, bh = bx1 - bx0, by1 - by0
    foot = layer_areas[0] if layer_areas else 0.0  # layer-0 footprint
    bbox_area = bw * bh
    return {
        "n_layers": n_layers,
        "foot_area": foot,                       # layer-0 polygon area (floor footprint)
        "total_area": sum(layer_areas),          # summed over layers (volume-ish)
        "max_layer_area": max(layer_areas) if layer_areas else 0.0,
        "bbox_w": bw,
        "bbox_h": bh,
        "bbox_area": bbox_area,
        "fill_ratio": (foot / bbox_area) if bbox_area > 0 else 0.0,
        "n_verts": len(layers[0]) if layers else 0,
    }


def block_features(blk: dict, n_bays: int) -> dict:
    """Per-block structural features (schedule + geometry + preference)."""
    r = blk["release_time"]
    d = blk["due_date"]
    p = blk["processing_time"]
    w = blk["workload"]
    prefs = blk["bay_preferences"]

    slack = d - r - p
    intrinsic_tard = max(0, r + p - d)

    # geometry over all orientations (smallest/canonical)
    geoms = [orient_geom(o) for o in blk["shape"]]
    g0 = geoms[0]
    foot_areas = [g["foot_area"] for g in geoms]
    bbox_areas = [g["bbox_area"] for g in geoms]
    nlayers = [g["n_layers"] for g in geoms]

    # preference structure
    prefs_arr = np.array(prefs, dtype=float)
    s_max = float(prefs_arr.max())
    # softmax-ish entropy over preferences (normalized to a distribution)
    pr = prefs_arr - prefs_arr.max()
    ex = np.exp(pr)
    pdist = ex / ex.sum()
    pref_entropy = float(-(pdist * np.log(pdist + 1e-12)).sum())
    # how many bays are "close" to the best (within 1 of max)
    n_good_bays = int((prefs_arr >= s_max - 1e-9).sum())

    return {
        "release": r, "due": d, "proc": p, "workload": w,
        "slack": slack,
        "intrinsic_tard": intrinsic_tard,
        "rel_slack": slack / p if p else 0.0,
        "pref_argmax": int(prefs_arr.argmax()),
        "pref_max": s_max,
        "pref_entropy": pref_entropy,
        "n_good_bays": n_good_bays,
        "n_orient": len(blk["shape"]),
        "n_layers0": g0["n_layers"],
        "n_layers_max": max(nlayers),
        "multi_layer": int(max(nlayers) > 1),
        "foot_area0": g0["foot_area"],
        "foot_area_min": min(foot_areas),
        "foot_area_max": max(foot_areas),
        "bbox_area0": g0["bbox_area"],
        "bbox_area_min": min(bbox_areas),
        "bbox_w0": g0["bbox_w"],
        "bbox_h0": g0["bbox_h"],
        "fill_ratio0": g0["fill_ratio"],
        "n_verts0": g0["n_verts"],
        "total_area0": g0["total_area"],
    }


def instance_frame(name: str):
    """Return (per-block list[dict], instance-level dict)."""
    d = load(name)
    n_bays = len(d["bays"])
    blocks = d["blocks"]
    rows = []
    for i, blk in enumerate(blocks):
        f = block_features(blk, n_bays)
        f["block_id"] = i
        f["instance"] = name
        rows.append(f)

    bays = d["bays"]
    bay_areas = [b["width"] * b["height"] for b in bays]
    total_bay_area = sum(bay_areas)

    releases = np.array([b["release_time"] for b in blocks])
    dues = np.array([b["due_date"] for b in blocks])
    procs = np.array([b["processing_time"] for b in blocks])
    works = np.array([b["workload"] for b in blocks])
    slacks = dues - releases - procs
    foot = np.array([r["foot_area0"] for r in rows])

    horizon = int(dues.max())
    t0 = int(releases.min())

    inst = {
        "instance": name,
        "n_blocks": len(blocks),
        "n_bays": n_bays,
        "w1": d["weights"]["w1"], "w2": d["weights"]["w2"], "w3": d["weights"]["w3"],
        "bay_areas": bay_areas,
        "total_bay_area": total_bay_area,
        "bay_dims": [(b["width"], b["height"]) for b in bays],
        "t_min_release": t0,
        "t_max_due": horizon,
        "horizon": horizon - t0,
        "rel_min": int(releases.min()), "rel_max": int(releases.max()),
        "due_min": int(dues.min()), "due_max": int(dues.max()),
        "proc_min": int(procs.min()), "proc_max": int(procs.max()), "proc_mean": float(procs.mean()),
        "work_min": int(works.min()), "work_max": int(works.max()), "work_mean": float(works.mean()),
        "slack_min": int(slacks.min()), "slack_max": int(slacks.max()),
        "slack_mean": float(slacks.mean()), "slack_median": float(np.median(slacks)),
        "n_intrinsic_tardy": int((slacks < 0).sum()),
        "frac_intrinsic_tardy": float((slacks < 0).mean()),
        "intrinsic_tard_sum": float(np.maximum(0, -slacks).sum()),
        "foot_area_mean": float(foot.mean()),
        "foot_area_sum": float(foot.sum()),
    }
    return rows, inst


def mandatory_presence(blk: dict) -> tuple[int, int]:
    """Interval [a,b) the block MUST occupy in any zero-tardiness schedule.

    A zero-tardiness schedule enters at e in [release, due-proc] and occupies
    [e, e+proc]. The intersection over all feasible e is [due-proc, release+proc].
    Empty when slack >= proc. Returns (a, b) with a<b, else None.
    """
    r, d, p = blk["release_time"], blk["due_date"], blk["processing_time"]
    a = d - p           # latest entry start
    b = r + p           # earliest exit
    lo, hi = max(r, a), min(d, b)
    if lo < hi:
        return lo, hi
    return None


def earliest_presence(blk: dict) -> tuple[int, int]:
    """Interval if the block enters at release: [release, release+proc)."""
    r, p = blk["release_time"], blk["processing_time"]
    return r, r + p


if __name__ == "__main__":
    rows, inst = instance_frame("prob_21")
    print(json.dumps(inst, indent=2, default=str))
    print("block0:", json.dumps(rows[0], indent=2, default=str))
