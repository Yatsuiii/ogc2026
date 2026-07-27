"""
Part 6 -- what predicts tardiness?

Joins per-block structural features (blocks_master.csv) with conflict-graph
features (conflict_nodes.csv) and the construction tardiness label, then fits
RandomForest (classifier for is_tardy, regressor for tardiness) and reports
permutation/impurity importance + mutual information + correlation. Tells us
which block properties drive tardiness -> what a constructor should prioritize.
"""
import os

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.feature_selection import mutual_info_classif
from sklearn.model_selection import cross_val_score

OUT = os.path.join(os.path.dirname(__file__), "feature_importance")
os.makedirs(OUT, exist_ok=True)
STAT = os.path.join(os.path.dirname(__file__), "statistics")
NET = os.path.join(os.path.dirname(__file__), "network_analysis")


def main():
    bm = pd.read_csv(os.path.join(STAT, "blocks_master.csv"))
    cn = pd.read_csv(os.path.join(NET, "conflict_nodes.csv"))
    df = bm.merge(cn[["instance", "block_id", "degree", "core", "clustering",
                      "betweenness", "tard", "is_tardy"]],
                  on=["instance", "block_id"], how="inner")
    # add a per-instance normalized congestion feature: degree / n_blocks
    df["deg_norm"] = df.groupby("instance")["degree"].transform(lambda s: s / max(1, s.max()))

    feats = ["release", "due", "proc", "workload", "slack", "rel_slack",
             "foot_area0", "bbox_area0", "bbox_w0", "bbox_h0", "fill_ratio0",
             "n_layers_max", "n_orient", "pref_max", "n_good_bays",
             "degree", "core", "clustering", "betweenness", "deg_norm"]
    feats = [f for f in feats if f in df.columns]
    X = df[feats].fillna(0.0).values
    y_cls = df["is_tardy"].values
    y_reg = df["tard"].values

    print(f"n_blocks={len(df)}  tardy_rate={y_cls.mean():.2%}")

    # ---- classifier ----
    clf = RandomForestClassifier(n_estimators=300, max_depth=None,
                                 min_samples_leaf=5, n_jobs=-1, random_state=0)
    auc = cross_val_score(clf, X, y_cls, cv=5, scoring="roc_auc", n_jobs=-1)
    print(f"\nRF classifier is_tardy: CV AUC = {auc.mean():.3f} +- {auc.std():.3f}")
    clf.fit(X, y_cls)
    imp = pd.Series(clf.feature_importances_, index=feats).sort_values(ascending=False)
    print("\nClassifier impurity importance (top):")
    print(imp.to_string())

    # ---- regressor ----
    reg = RandomForestRegressor(n_estimators=300, min_samples_leaf=5,
                                n_jobs=-1, random_state=0)
    r2 = cross_val_score(reg, X, y_reg, cv=5, scoring="r2", n_jobs=-1)
    print(f"\nRF regressor tardiness: CV R2 = {r2.mean():.3f} +- {r2.std():.3f}")
    reg.fit(X, y_reg)
    impr = pd.Series(reg.feature_importances_, index=feats).sort_values(ascending=False)
    print("\nRegressor importance (top):")
    print(impr.to_string())

    # ---- mutual information + pearson ----
    mi = mutual_info_classif(X, y_cls, random_state=0)
    mis = pd.Series(mi, index=feats).sort_values(ascending=False)
    print("\nMutual information with is_tardy (top):")
    print(mis.to_string())

    pear = pd.Series({f: np.corrcoef(df[f].fillna(0), y_reg)[0, 1] for f in feats}
                     ).sort_values(key=abs, ascending=False)
    print("\nPearson corr with tardiness (signed, top |r|):")
    print(pear.to_string())

    out = pd.DataFrame({"feature": feats,
                        "clf_importance": clf.feature_importances_,
                        "reg_importance": reg.feature_importances_,
                        "mutual_info": mi,
                        "pearson_tard": [np.corrcoef(df[f].fillna(0), y_reg)[0, 1] for f in feats]})
    out.sort_values("clf_importance", ascending=False).to_csv(
        os.path.join(OUT, "tardiness_importance.csv"), index=False)
    print("\nwrote feature_importance/tardiness_importance.csv")


if __name__ == "__main__":
    main()
