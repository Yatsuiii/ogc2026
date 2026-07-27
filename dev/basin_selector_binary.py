"""Binary v95-vs-v98 static basin selector with v102 abstention.

The three-way CART (dev/basin_selector.py) was rejected: v102 is the oracle-best arm on
only 3/40 instances (prob_37/38/39), so LOOCV can never learn it reliably as a class, and a
single missed v102 call (prob_38) cost 6.78M of the 14.2M total regret by itself.

This version removes v102 as a learned class entirely. It is a binary v95/v98 regret-loss
CART; each leaf either commits to the majority binary arm (when the leaf is sufficiently
pure) or ABSTAINS to the canonical v102 engine (when it is not). Hyperparameters (depth,
min_leaf, abstention purity threshold) are chosen by NESTED leave-one-out: for each outer
held-out instance, the grid search is scored by an inner LOOCV over the other 39 instances
only, so no threshold is ever tuned against the instance it is later scored on.
"""
from __future__ import annotations

from basin_selector import ARMS, build_dataset  # noqa: F401  (ARMS kept for reference)

BINARY_ARMS = ["v95", "v98"]
FALLBACK_ARM = "v102"

DEPTHS = [1, 2, 3]
MIN_LEAFS = [3, 5]
THRESHOLDS = [0.6, 0.7, 0.8, 0.9, 1.0]


def binary_label(row):
    return "v95" if row["objs"]["v95"] <= row["objs"]["v98"] else "v98"


def leaf_arm(rows, threshold):
    """Majority binary arm if the leaf is pure enough (>=threshold agreement with the
    per-instance binary label), else abstain to the v102 fallback."""
    labels = [binary_label(r) for r in rows]
    n95 = labels.count("v95")
    n98 = len(labels) - n95
    majority = "v95" if n95 >= n98 else "v98"
    purity = max(n95, n98) / len(labels)
    if purity >= threshold:
        return majority
    return FALLBACK_ARM


def leaf_cost(rows, threshold):
    arm = leaf_arm(rows, threshold)
    return sum(r["objs"][arm] for r in rows)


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


def fit_tree_abstain(rows, max_depth, min_leaf, purity_threshold, depth=0):
    node = Node()
    node.arm = leaf_arm(rows, purity_threshold)

    if depth >= max_depth or len(rows) < 2 * min_leaf:
        return node

    total_cost = leaf_cost(rows, purity_threshold)
    best_split = None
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
            cost = (leaf_cost(left, purity_threshold)
                    + leaf_cost(right, purity_threshold))
            if best_split is None or cost < best_split[2]:
                best_split = (feat, th, cost, left, right)

    if best_split is None or best_split[2] >= total_cost - 1e-9:
        return node

    feat, th, _cost, left_rows, right_rows = best_split
    node.is_leaf = False
    node.feature = feat
    node.threshold = th
    node.left = fit_tree_abstain(left_rows, max_depth, min_leaf, purity_threshold, depth + 1)
    node.right = fit_tree_abstain(right_rows, max_depth, min_leaf, purity_threshold, depth + 1)
    return node


def inner_loocv_total(rows, max_depth, min_leaf, purity_threshold):
    total = 0.0
    for j in range(len(rows)):
        train = rows[:j] + rows[j + 1:]
        tree = fit_tree_abstain(train, max_depth, min_leaf, purity_threshold)
        arm = tree.predict(rows[j]["feats"])
        total += rows[j]["objs"][arm]
    return total


def nested_loocv(rows):
    outer_total = 0.0
    routed = {"v95": 0, "v98": 0, "v102": 0}
    detail = {}
    chosen_configs = {}

    for i in range(len(rows)):
        held = rows[i]
        train_all = rows[:i] + rows[i + 1:]

        best_cfg, best_inner = None, None
        for depth in DEPTHS:
            for min_leaf in MIN_LEAFS:
                for th in THRESHOLDS:
                    inner_total = inner_loocv_total(train_all, depth, min_leaf, th)
                    if best_inner is None or inner_total < best_inner:
                        best_inner, best_cfg = inner_total, (depth, min_leaf, th)

        final_tree = fit_tree_abstain(train_all, *best_cfg)
        arm = final_tree.predict(held["feats"])
        obj = held["objs"][arm]
        outer_total += obj
        routed[arm] += 1
        chosen_configs[held["name"]] = best_cfg
        detail[held["name"]] = (arm, obj, binary_label(held))

    return outer_total, routed, detail, chosen_configs


def main():
    rows = build_dataset()
    oracle_binary = sum(r["objs"][binary_label(r)] for r in rows)
    print(f"Binary (v95/v98) oracle: {oracle_binary:.0f}")

    n95 = sum(1 for r in rows if binary_label(r) == "v95")
    print(f"Binary label distribution: v95={n95} v98={len(rows) - n95}")

    v102_wins = [r["name"] for r in rows
                 if r["objs"]["v102"] < min(r["objs"]["v95"], r["objs"]["v98"])]
    print(f"v102-only-best instances (excluded from labels): {v102_wins}")

    print("\nRunning nested LOOCV (grid: "
          f"{len(DEPTHS)}x{len(MIN_LEAFS)}x{len(THRESHOLDS)} configs, "
          f"{len(rows)} outer folds)...")
    total, routed, detail, configs = nested_loocv(rows)

    print(f"\nNested-LOOCV predicted total: {total:.0f}")
    print(f"Regret vs 3-way oracle (181,892,917): {total - 181_892_917:.0f} "
          f"({(total - 181_892_917) / 181_892_917 * 100:.2f}%)")
    print(f"Routed: v95={routed['v95']} v98={routed['v98']} v102(fallback)={routed['v102']}")

    gate_total = total <= 184_000_000

    regrets = []
    for r in rows:
        arm, obj, blabel = detail[r["name"]]
        oracle_arm = min(ARMS, key=lambda a: r["objs"][a])
        oracle_obj = r["objs"][oracle_arm]
        regrets.append((obj - oracle_obj, r["name"], arm, oracle_arm, obj, oracle_obj))
    regrets.sort(reverse=True)

    print("\nWorst 5 misrouting regrets:")
    for reg, name, arm, oracle_arm, obj, oracle_obj in regrets[:5]:
        print(f"  {name}: routed={arm} obj={obj:.0f}  true_best={oracle_arm} "
              f"obj={oracle_obj:.0f}  regret={reg:.0f}")

    max_regret = regrets[0][0]
    gate_max_regret = max_regret <= 1_000_000

    print("\nDecisions for prob_27, prob_33, prob_38, prob_39:")
    for name in ["prob_27", "prob_33", "prob_38", "prob_39"]:
        arm, obj, blabel = detail[name]
        print(f"  {name}: routed={arm}  (binary label would be {blabel}), config={configs[name]}")

    p38_arm = detail["prob_38"][0]
    gate_p38 = p38_arm in ("v102", "v95")

    print(f"\nGate 1 (nested-LOOCV total <= 184,000,000): "
          f"{'PASS' if gate_total else 'FAIL'} ({total:.0f})")
    print(f"Gate 2 (max single-instance regret <= 1,000,000): "
          f"{'PASS' if gate_max_regret else 'FAIL'} ({max_regret:.0f})")
    print(f"Gate 3 (prob_38 routes to v102 or v95, never v98): "
          f"{'PASS' if gate_p38 else 'FAIL'} (routed={p38_arm})")

    all_pass = gate_total and gate_max_regret and gate_p38
    print(f"\nOVERALL GATE: {'PASS -- proceed to free pre-search router + full-40' if all_pass else 'FAIL -- STOP'}")

    return rows, total, routed, detail, all_pass


if __name__ == "__main__":
    main()
