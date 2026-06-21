"""
Synthetic OGC 2026 instance generator.

Produces JSON instances matching the official format: rectangular bays,
polygonal multi-layer blocks with multiple rotation orientations, time
windows, workloads, bay preferences (sum to 100), and (w1, w2, w3) weights.

Usage:
    python generator.py --blocks 50 --bays 3 --seed 42 \
                        --out instances/gen_b50_n3_s42.json
    python generator.py --suite          # write a default benchmark suite
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random


# ---------------------------------------------------------------------------
# Polygon generation
# ---------------------------------------------------------------------------

def _convex_polygon(n_vertices: int, w: float, h: float,
                    rng: random.Random) -> list[list[float]]:
    """Convex polygon with n_vertices roughly bounded by w x h, centered at origin."""
    # Sample n distinct angles, build vertices on a perturbed ellipse
    angles = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n_vertices))
    # Ensure separation -- bail if degenerate
    while any(angles[i + 1] - angles[i] < 0.1 for i in range(len(angles) - 1)):
        angles = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n_vertices))
    pts = []
    rx, ry = w / 2, h / 2
    for a in angles:
        scale = rng.uniform(0.75, 1.0)
        x = round(rx * math.cos(a) * scale, 4)
        y = round(ry * math.sin(a) * scale, 4)
        pts.append([x, y])
    return pts


def _stacked_layers(base: list[list[float]], n_layers: int,
                    rng: random.Random) -> list[list[list[float]]]:
    """Build n_layers stacked polygons, each smaller than the one below."""
    if n_layers == 1:
        return [base]
    cx = sum(p[0] for p in base) / len(base)
    cy = sum(p[1] for p in base) / len(base)
    layers = [base]
    factor = 1.0
    for _ in range(n_layers - 1):
        factor *= rng.uniform(0.55, 0.85)
        layer = [[round(cx + (p[0] - cx) * factor, 4),
                  round(cy + (p[1] - cy) * factor, 4)]
                 for p in base]
        layers.append(layer)
    return layers


def _rotate(verts: list[list[float]], theta: float) -> list[list[float]]:
    c, s = math.cos(theta), math.sin(theta)
    return [[round(p[0] * c - p[1] * s, 4),
             round(p[0] * s + p[1] * c, 4)] for p in verts]


def _anchor_to_first(layers: list[list[list[float]]]) -> list[list[list[float]]]:
    """Translate so the first vertex of the first layer is exactly (0, 0)."""
    dx, dy = -layers[0][0][0], -layers[0][0][1]
    return [[[round(p[0] + dx, 4), round(p[1] + dy, 4)] for p in layer]
            for layer in layers]


def _make_orientations(layers: list[list[list[float]]],
                       n_orient: int) -> list[dict]:
    """Rotate the layered block into n_orient orientations."""
    out = []
    for i in range(n_orient):
        theta = i * (2 * math.pi / n_orient)
        rotated = [_rotate(layer, theta) for layer in layers]
        anchored = _anchor_to_first(rotated)
        # Re-anchor first layer's first vertex exactly to (0, 0)
        anchored[0][0] = [0.0, 0.0]
        out.append({"orientation": i, "layers": anchored})
    return out


def _block_aabb(orient_layers: list[list[list[float]]]) -> tuple[float, float, float, float]:
    """AABB across all layers of one orientation."""
    all_v = [v for L in orient_layers for v in L]
    xs = [v[0] for v in all_v]
    ys = [v[1] for v in all_v]
    return min(xs), min(ys), max(xs), max(ys)


# ---------------------------------------------------------------------------
# Block & instance generation
# ---------------------------------------------------------------------------

def _gen_block(bays: list[dict], horizon: int, rng: random.Random,
               size_range=(4, 16), tightness=0.4) -> dict:
    """Generate one block. Re-tries shape if no orientation fits any bay."""
    n_vertices = rng.choice([4, 4, 5, 6])
    n_layers   = rng.choices([1, 2, 3], weights=[5, 3, 2])[0]
    n_orient   = rng.choice([2, 4, 4, 8])

    # Loop until at least one orientation fits some bay
    for _ in range(30):
        w = rng.randint(size_range[0], size_range[1])
        h = rng.randint(size_range[0], size_range[1])
        base = _convex_polygon(n_vertices, w, h, rng)
        layers = _stacked_layers(base, n_layers, rng)
        orientations = _make_orientations(layers, n_orient)

        any_fits = False
        for o in orientations:
            mn_x, mn_y, mx_x, mx_y = _block_aabb(o["layers"])
            bw, bh = mx_x - mn_x, mx_y - mn_y
            if any(bw <= b["width"] and bh <= b["height"] for b in bays):
                any_fits = True
                break
        if any_fits:
            break

    # Timing
    proc = rng.randint(3, 12)
    # Release in [0, horizon - proc - slack]
    release = rng.randint(0, max(1, int(horizon * 0.8) - proc))
    # Due date: release + proc + random slack scaled by tightness (smaller = tighter)
    max_slack = max(2, int((horizon - release - proc) * tightness))
    due = release + proc + rng.randint(0, max_slack)

    # Workload roughly area-driven
    area = max(1.0, (mx_x - mn_x) * (mx_y - mn_y))
    workload = max(1, int(area * rng.uniform(0.5, 1.5)))

    # Bay preferences -- sum to 100, sometimes peaked
    n_bays = len(bays)
    raw = [rng.random() + 0.1 for _ in range(n_bays)]
    if rng.random() < 0.5:
        favorite = rng.randint(0, n_bays - 1)
        raw[favorite] *= rng.uniform(2.0, 5.0)
    total = sum(raw)
    prefs = [int(p / total * 100) for p in raw]
    prefs[0] += 100 - sum(prefs)  # round-off fix
    # Avoid negatives from rounding
    for i in range(n_bays):
        if prefs[i] < 0:
            prefs[0] += prefs[i]
            prefs[i] = 0

    return {
        "release_time": release,
        "due_date":     due,
        "processing_time": proc,
        "workload":     workload,
        "bay_preferences": prefs,
        "shape": orientations,
    }


def generate_instance(name: str, n_blocks: int, n_bays: int,
                      seed: int = 42, tightness: float = 0.5,
                      density: float = 1.0, difficulty: str = "normal") -> dict:
    """
    Build a synthetic instance.

    tightness in (0, 1]: smaller = tighter due dates (more tardiness pressure).
    density   > 0:        higher = more blocks competing for less time / space.
    difficulty: "normal" -- balanced; "hard" -- tight geometry + schedule for
                            stress-testing optimizers.
    """
    rng = random.Random(seed)

    if difficulty == "hard":
        bay_w_range = (40, 90)
        bay_h_range = (12, 22)
        block_size_range = (8, 22)
        avg_block_area_est = 200
    else:
        bay_w_range = (60, 140)
        bay_h_range = (15, 28)
        block_size_range = (4, 16)
        avg_block_area_est = 100

    bays = []
    for _ in range(n_bays):
        bays.append({
            "width":  rng.randint(*bay_w_range),
            "height": rng.randint(*bay_h_range),
        })

    avg_proc = 7
    avg_bay_area = sum(b["width"] * b["height"] for b in bays) / n_bays
    parallel_per_bay = max(1.0, avg_bay_area / (avg_block_area_est * 4))
    horizon = max(20, int(n_blocks * avg_proc / (n_bays * parallel_per_bay) * (1.5 / density)))

    blocks = [_gen_block(bays, horizon, rng,
                         size_range=block_size_range, tightness=tightness)
              for _ in range(n_blocks)]

    weights = {
        "w1": rng.choice([1000, 2667, 10000, 26667]),
        "w2": rng.choice([5, 7, 10, 15]),
        "w3": rng.choice([20, 50, 100, 300]),
    }

    return {
        "name":    name,
        "bays":    bays,
        "blocks":  blocks,
        "weights": weights,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _write_instance(inst: dict, path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(inst, f, indent=2)
    print(f"wrote {path}  ({len(inst['blocks'])} blocks, {len(inst['bays'])} bays)")


def _suite(out_dir: str, difficulty: str = "normal"):
    specs = [
        # (n_blocks, n_bays, seed, tightness, density)
        (20,  2, 1, 0.6, 1.0),
        (20,  3, 2, 0.4, 1.0),
        (50,  3, 3, 0.5, 1.0),
        (50,  3, 4, 0.3, 1.2),
        (100, 4, 5, 0.5, 1.0),
        (100, 4, 6, 0.4, 1.1),
        (200, 5, 7, 0.5, 1.0),
    ]
    prefix = "hard" if difficulty == "hard" else "gen"
    for n_b, n_y, seed, tight, dens in specs:
        name = f"{prefix}_b{n_b}_n{n_y}_s{seed}"
        inst = generate_instance(
            name, n_b, n_y,
            seed=seed, tightness=tight, density=dens,
            difficulty=difficulty)
        _write_instance(inst, os.path.join(out_dir, f"{name}.json"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blocks", type=int)
    ap.add_argument("--bays", type=int, default=3)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--tightness", type=float, default=0.5)
    ap.add_argument("--density", type=float, default=1.0)
    ap.add_argument("--out", type=str)
    ap.add_argument("--suite", action="store_true",
                    help="generate the default benchmark suite into instances/")
    ap.add_argument("--difficulty", choices=["normal", "hard"], default="normal")
    args = ap.parse_args()

    if args.suite:
        _suite(os.path.join(os.path.dirname(__file__), "instances"),
               difficulty=args.difficulty)
        return

    if args.blocks is None:
        ap.error("--blocks required unless --suite")

    name = f"gen_b{args.blocks}_n{args.bays}_s{args.seed}"
    inst = generate_instance(name, args.blocks, args.bays,
                             seed=args.seed,
                             tightness=args.tightness,
                             density=args.density)
    out = args.out or os.path.join(os.path.dirname(__file__),
                                   "instances", f"{name}.json")
    _write_instance(inst, out)


if __name__ == "__main__":
    main()
