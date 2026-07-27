"""Generate the figures: congestion heatmaps, area-LB bars, ordering comparison,
feature importance. Uses CSVs produced by the other scripts."""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ogc_lib import load, block_features, mandatory_presence  # noqa: E402

HERE = os.path.dirname(__file__)
G = os.path.join(HERE, "graphs")
H = os.path.join(HERE, "heatmaps")
for d in (G, H):
    os.makedirs(d, exist_ok=True)


def heatmap(name):
    d = load(name)
    nb = len(d["bays"])
    horizon = max(b["due_date"] for b in d["blocks"]) + 1
    area = [b["width"] * b["height"] for b in d["bays"]]
    M = np.zeros((nb, horizon))
    for blk in d["blocks"]:
        bay = int(np.argmax(blk["bay_preferences"]))
        foot = block_features(blk, nb)["foot_area0"]
        mp = mandatory_presence(blk)
        if mp:
            a, b = mp
            M[bay, a:b] += foot
    for j in range(nb):
        M[j] /= area[j]
    fig, ax = plt.subplots(figsize=(10, 2 + 0.4 * nb))
    im = ax.imshow(M, aspect="auto", cmap="hot", vmin=0, vmax=max(1.0, M.max()))
    ax.set_xlabel("time"); ax.set_ylabel("bay")
    ax.set_title(f"{name}: mandatory-presence area demand / bay capacity "
                 f"(pref assignment). >1 (white) = unavoidable overflow")
    fig.colorbar(im, ax=ax, label="demand / capacity")
    fig.tight_layout(); fig.savefig(os.path.join(H, f"congestion_{name}.png"), dpi=110)
    plt.close(fig)


def area_lb_bar():
    df = pd.read_csv(os.path.join(HERE, "statistics", "capacity_test.csv")).sort_values("k")
    fig, ax = plt.subplots(figsize=(13, 4))
    ax.bar(df["instance"], df["peak_global_mand_frac"], color="steelblue")
    ax.axhline(1.0, color="red", ls="--", label="total capacity (Z1 unavoidable above)")
    ax.set_xticklabels(df["instance"], rotation=90, fontsize=7)
    ax.set_ylabel("peak global mandatory area / total bay area")
    ax.set_title("Tight Z1 lower-bound signal: global mandatory-presence peak vs total capacity")
    ax.legend(); fig.tight_layout()
    fig.savefig(os.path.join(G, "area_lb_global.png"), dpi=110); plt.close(fig)


def ordering_bar():
    df = pd.read_csv(os.path.join(HERE, "experiments", "construction_grid.csv"))
    o = df[(df.kind == "order") & df.feasible].pivot_table(
        index="instance", columns="rule", values="Z1").dropna()
    rel = o.div(o["edd"], axis=0).drop(columns=["edd"])
    med = rel.median().sort_values()
    fig, ax = plt.subplots(figsize=(8, 4))
    colors = ["green" if v < 1 else "firebrick" for v in med.values]
    ax.bar(med.index, med.values, color=colors)
    ax.axhline(1.0, color="k", ls="--", label="EDD baseline")
    ax.set_ylabel("median construction Z1 / EDD Z1")
    ax.set_title("Ordering rules vs EDD (construction Z1, lower=better). release wins.")
    ax.set_xticklabels(med.index, rotation=30, ha="right")
    ax.legend(); fig.tight_layout()
    fig.savefig(os.path.join(G, "ordering_vs_edd.png"), dpi=110); plt.close(fig)


def importance_bar():
    p = os.path.join(HERE, "feature_importance", "tardiness_importance.csv")
    if not os.path.exists(p):
        return
    df = pd.read_csv(p).sort_values("clf_importance", ascending=True).tail(12)
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.barh(df["feature"], df["clf_importance"], color="darkorange")
    ax.set_title("RandomForest importance for predicting block tardiness")
    fig.tight_layout(); fig.savefig(os.path.join(G, "tardiness_importance.png"), dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    for nm in ["prob_31", "prob_38", "prob_27", "prob_21", "prob_5", "prob_1"]:
        heatmap(nm)
    area_lb_bar()
    ordering_bar()
    importance_bar()
    print("figures written to graphs/ and heatmaps/")
