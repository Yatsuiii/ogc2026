"""Zero-cost static basin selector: offline CART over free pre-search features,
picking exactly one of {v95, v98, v102} to run for the entire 300s budget.

No runtime probing, no second arm. Trained by objective-regret (not accuracy),
depth<=4, min leaf>=3, gated by leave-one-instance-out.

Usage:
    python3 dev/basin_selector.py            # fit + report + LOOCV
    python3 dev/basin_selector.py --tree     # also dump the fitted tree text
"""
from __future__ import annotations

import json
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, "dev")

ARMS = ["v95", "v98", "v102"]
RESULT_FILES = {
    "v95": os.path.join(DEV, "full40_v95_hybrid_stableblob_300.json"),
    "v98": os.path.join(DEV, "full40_v98_access_layout_12m_300.json"),
    "v102": os.path.join(DEV, "full40_v102_router_300.json"),
}

INSTANCES = [(f"prob_{i}", os.path.join(
    ROOT, "dev/instances" if i <= 20 else "dev/instances2", f"prob_{i}.json"))
    for i in range(1, 41)]


def _poly_area(poly: list) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def _bbox(poly: list) -> tuple[float, float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return max(xs) - min(xs), max(ys) - min(ys)


def _quantile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = q * (len(s) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return s[lo]
    frac = idx - lo
    return s[lo] * (1 - frac) + s[hi] * frac


def _entropy(counts: list[int]) -> float:
    total = sum(counts)
    if total == 0:
        return 0.0
    h = 0.0
    for c in counts:
        if c == 0:
            continue
        p = c / total
        h -= p * math.log2(p)
    return h


def extract_features(prob: dict) -> dict[str, float]:
    bays = prob["bays"]
    blocks = prob["blocks"]
    weights = prob["weights"]
    n_blocks = len(blocks)
    n_bays = len(bays)
    bay_area_total = sum(b["width"] * b["height"] for b in bays)

    areas, aspects, slacks, workloads = [], [], [], []
    pref_concentration = []  # per-block: max bay-weight fraction (0..1), a peakiness proxy
    pref_argmax = []  # per-block: preferred bay index (argmax weight)
    windows = []  # (release, release+proc) busy windows

    for blk in blocks:
        poly0 = blk["shape"][0]["layers"][0]
        area = _poly_area(poly0)
        w, h = _bbox(poly0)
        aspect = max(w, h) / max(min(w, h), 1e-6)
        areas.append(area)
        aspects.append(aspect)

        rel, due, proc = blk["release_time"], blk["due_date"], blk["processing_time"]
        slacks.append(due - rel - proc)
        workloads.append(blk.get("workload", 0))
        windows.append((rel, rel + proc))

        prefs = blk["bay_preferences"]
        pref_concentration.append(max(prefs) / 100.0)
        pref_argmax.append(prefs.index(max(prefs)))

    # Temporal overlap density: average pairwise processing-window overlap fraction.
    max_t = max(w[1] for w in windows) if windows else 1
    # discretize into a coarse timeline and count concurrency
    n_bins = 200
    t0 = min(w[0] for w in windows) if windows else 0
    span = max(max_t - t0, 1)
    concurrency = [0] * n_bins
    for rel, end in windows:
        b0 = int((rel - t0) / span * n_bins)
        b1 = int((end - t0) / span * n_bins)
        b0 = max(0, min(n_bins - 1, b0))
        b1 = max(b0, min(n_bins - 1, b1))
        for b in range(b0, b1 + 1):
            concurrency[b] += 1
    mean_concurrency = sum(concurrency) / n_bins
    max_concurrency = max(concurrency)

    # Crane-conflict density proxy: fraction of block pairs with both temporal overlap
    # AND the same argmax-preferred bay (cheap O(n^2) is fine for n<=250, 40 instances).
    conflict_pairs = 0
    total_pairs = 0
    step = 1 if n_blocks <= 150 else 2  # subsample large instances for speed
    idxs = list(range(0, n_blocks, step))
    for ii, i in enumerate(idxs):
        ri0, ri1 = windows[i]
        for j in idxs[ii + 1:]:
            total_pairs += 1
            rj0, rj1 = windows[j]
            if ri0 >= rj1 or rj0 >= ri1:
                continue
            if pref_argmax[i] != pref_argmax[j]:
                continue
            conflict_pairs += 1
    conflict_density = conflict_pairs / max(total_pairs, 1)

    # Preference entropy/spread: histogram of argmax-preferred bay index, plus mean
    # concentration (how peaked each block's per-bay preference vector is).
    hist = [0] * n_bays
    for b in pref_argmax:
        hist[b] += 1
    pref_entropy = _entropy(hist)
    pref_concentration_mean = sum(pref_concentration) / n_blocks

    total_block_area = sum(areas)

    feats = {
        "n_blocks": float(n_blocks),
        "n_bays": float(n_bays),
        "bay_area_total": float(bay_area_total),
        "fill_ratio": total_block_area / max(bay_area_total, 1e-6),
        "area_mean_norm": (sum(areas) / n_blocks) / max(bay_area_total, 1e-6),
        "area_p90_norm": _quantile(areas, 0.9) / max(bay_area_total, 1e-6),
        "area_std_norm": (
            (sum((a - sum(areas) / n_blocks) ** 2 for a in areas) / n_blocks) ** 0.5
        ) / max(bay_area_total, 1e-6),
        "slack_mean": sum(slacks) / n_blocks,
        "slack_p10": _quantile(slacks, 0.1),
        "slack_p50": _quantile(slacks, 0.5),
        "slack_p90": _quantile(slacks, 0.9),
        "slack_neg_frac": sum(1 for s in slacks if s < 0) / n_blocks,
        "workload_mean": sum(workloads) / n_blocks,
        "workload_p90": _quantile(workloads, 0.9),
        "temporal_overlap_mean": mean_concurrency / n_blocks,
        "temporal_overlap_max": max_concurrency / n_blocks,
        "crane_conflict_density": conflict_density,
        "w1_w2_ratio": weights["w1"] / max(weights["w2"], 1e-6),
        "w1_w3_ratio": weights["w1"] / max(weights["w3"], 1e-6),
        "w2_w3_ratio": weights["w2"] / max(weights["w3"], 1e-6),
        "pref_concentration_mean": pref_concentration_mean,
        "pref_entropy": pref_entropy,
        "aspect_mean": sum(aspects) / n_blocks,
        "aspect_std": (
            (sum((a - sum(aspects) / n_blocks) ** 2 for a in aspects) / n_blocks) ** 0.5
        ),
        "blocks_per_bay": n_blocks / max(n_bays, 1),
    }
    return feats


def build_dataset():
    results = {arm: json.load(open(path)) for arm, path in RESULT_FILES.items()}
    rows = []
    for name, path in INSTANCES:
        prob = json.load(open(path))
        feats = extract_features(prob)
        objs = {arm: results[arm][name]["obj"] for arm in ARMS}
        best_arm = min(objs, key=lambda a: objs[a])
        rows.append({"name": name, "feats": feats, "objs": objs, "best": best_arm})
    return rows


# ---------------------------------------------------------------------------
# Regret-loss CART: at each leaf, predict the single arm minimizing summed
# objective over the leaf's instances. Splits are chosen to minimize the
# resulting total objective (equivalently: total regret vs the oracle).
# ---------------------------------------------------------------------------

FEATURE_NAMES = None  # set from first row


def leaf_cost_and_arm(rows):
    """Return (best_arm, total_obj_if_this_arm) for a set of rows."""
    best_arm, best_total = None, None
    for arm in ARMS:
        total = sum(r["objs"][arm] for r in rows)
        if best_total is None or total < best_total:
            best_arm, best_total = arm, total
    return best_arm, best_total


class Node:
    def __init__(self):
        self.is_leaf = True
        self.arm = None
        self.feature = None
        self.threshold = None
        self.left = None
        self.right = None

    def predict(self, feats):
        node = self
        while not node.is_leaf:
            node = node.left if feats[node.feature] <= node.threshold else node.right
        return node.arm


def fit_tree(rows, max_depth=4, min_leaf=3, depth=0):
    node = Node()
    arm, total = leaf_cost_and_arm(rows)
    node.arm = arm

    if depth >= max_depth or len(rows) < 2 * min_leaf:
        return node

    best_split = None  # (feature, threshold, total_cost, left_rows, right_rows)
    feat_names = list(rows[0]["feats"].keys())
    for feat in feat_names:
        vals = sorted(set(r["feats"][feat] for r in rows))
        if len(vals) < 2:
            continue
        thresholds = [(vals[i] + vals[i + 1]) / 2.0 for i in range(len(vals) - 1)]
        for th in thresholds:
            left = [r for r in rows if r["feats"][feat] <= th]
            right = [r for r in rows if r["feats"][feat] > th]
            if len(left) < min_leaf or len(right) < min_leaf:
                continue
            _, left_total = leaf_cost_and_arm(left)
            _, right_total = leaf_cost_and_arm(right)
            cost = left_total + right_total
            if best_split is None or cost < best_split[2]:
                best_split = (feat, th, cost, left, right)

    if best_split is None or best_split[2] >= total - 1e-9:
        return node

    feat, th, cost, left_rows, right_rows = best_split
    node.is_leaf = False
    node.feature = feat
    node.threshold = th
    node.left = fit_tree(left_rows, max_depth, min_leaf, depth + 1)
    node.right = fit_tree(right_rows, max_depth, min_leaf, depth + 1)
    return node


def print_tree(node, indent=0, feat_labels=None):
    pad = "  " * indent
    if node.is_leaf:
        print(f"{pad}-> arm={node.arm}")
        return
    print(f"{pad}if {node.feature} <= {node.threshold:.5g}:")
    print_tree(node.left, indent + 1)
    print(f"{pad}else:")
    print_tree(node.right, indent + 1)


def loocv(rows, max_depth=4, min_leaf=3):
    total_pred = 0.0
    predictions = {}
    for i, held in enumerate(rows):
        train = rows[:i] + rows[i + 1:]
        tree = fit_tree(train, max_depth, min_leaf)
        arm = tree.predict(held["feats"])
        obj = held["objs"][arm]
        total_pred += obj
        predictions[held["name"]] = (arm, obj, held["best"])
    return total_pred, predictions


def main():
    rows = build_dataset()
    oracle_total = sum(r["objs"][r["best"]] for r in rows)
    print(f"Training oracle (3-way min, N={len(rows)}): {oracle_total:.0f}")

    label_counts = {}
    for r in rows:
        label_counts[r["best"]] = label_counts.get(r["best"], 0) + 1
    print("Label distribution:", label_counts)

    full_tree = fit_tree(rows, max_depth=4, min_leaf=3)
    print("\nFull-data tree (for inspection only, not used for prediction):")
    print_tree(full_tree)

    full_pred_total = 0.0
    full_preds = {}
    for r in rows:
        arm = full_tree.predict(r["feats"])
        full_pred_total += r["objs"][arm]
        full_preds[r["name"]] = arm
    print(f"\nFull-data tree resubstitution total: {full_pred_total:.0f} "
          f"(regret vs oracle: {full_pred_total - oracle_total:.0f})")

    loocv_total, preds = loocv(rows, max_depth=4, min_leaf=3)
    print(f"\nLOOCV predicted total: {loocv_total:.0f}")
    print(f"LOOCV regret vs oracle: {loocv_total - oracle_total:.0f} "
          f"({(loocv_total - oracle_total) / oracle_total * 100:.2f}%)")

    gate = 183_000_000
    print(f"\nGate (<= {gate}): {'PASS' if loocv_total <= gate else 'FAIL'}")

    print("\nPer-instance LOOCV selection:")
    print(f"{'instance':<10}{'loocv_arm':<10}{'oracle_arm':<12}{'match':<7}{'loocv_obj':>14}{'oracle_obj':>14}")
    mismatches = 0
    for name, (arm, obj, best) in sorted(preds.items(), key=lambda x: int(x[0].split('_')[1])):
        match = "yes" if arm == best else "NO"
        if arm != best:
            mismatches += 1
        oracle_obj = next(r["objs"][best] for r in rows if r["name"] == name)
        print(f"{name:<10}{arm:<10}{best:<12}{match:<7}{obj:>14.0f}{oracle_obj:>14.0f}")
    print(f"\nMismatches: {mismatches}/{len(rows)}")

    return rows, full_tree, loocv_total, oracle_total


if __name__ == "__main__":
    main()
