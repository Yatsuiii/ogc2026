"""
Part 1 -- reverse engineer the benchmark.

Builds master per-block and per-instance feature tables, then mines for
generation rules, scaling laws, families and correlations.
"""
import os

import numpy as np
import pandas as pd

from ogc_lib import all_instance_names, instance_frame, load

OUT = os.path.join(os.path.dirname(__file__), "statistics")
os.makedirs(OUT, exist_ok=True)


def build_tables():
    block_rows, inst_rows = [], []
    for name in all_instance_names():
        brows, inst = instance_frame(name)
        block_rows.extend(brows)
        inst_rows.append(inst)
    bdf = pd.DataFrame(block_rows)
    idf = pd.DataFrame(inst_rows)
    idf["k"] = idf["instance"].str.split("_").str[1].astype(int)
    idf = idf.sort_values("k").reset_index(drop=True)
    return bdf, idf


def main():
    bdf, idf = build_tables()
    bdf.to_csv(os.path.join(OUT, "blocks_master.csv"), index=False)
    # instance table without list-columns for clean CSV
    idf_csv = idf.drop(columns=["bay_areas", "bay_dims"])
    idf_csv.to_csv(os.path.join(OUT, "instances_master.csv"), index=False)

    print("=" * 80)
    print("INSTANCE OVERVIEW (sorted by k)")
    print("=" * 80)
    cols = ["instance", "n_blocks", "n_bays", "w1", "w2", "w3", "horizon",
            "proc_mean", "slack_mean", "slack_min", "frac_intrinsic_tardy",
            "total_bay_area", "foot_area_sum"]
    with pd.option_context("display.width", 200, "display.max_columns", 50):
        print(idf[cols].to_string(index=False))

    # ---- scaling: n_blocks vs n_bays, horizon, area --------------------------
    print("\n" + "=" * 80)
    print("SCALING LAWS")
    print("=" * 80)
    print("n_blocks values:", sorted(idf["n_blocks"].unique()))
    print("n_bays values  :", sorted(idf["n_bays"].unique()))
    print("\nblocks-per-bay distribution:")
    idf["blocks_per_bay"] = idf["n_blocks"] / idf["n_bays"]
    print(idf.groupby("n_blocks")["n_bays"].apply(lambda s: sorted(s.unique())).to_string())

    # area scaling: total bay area vs n_blocks
    for c in ["total_bay_area", "horizon", "foot_area_sum"]:
        r = np.corrcoef(idf["n_blocks"], idf[c])[0, 1]
        print(f"corr(n_blocks, {c}) = {r:.3f}")

    # ---- weight reverse engineering ------------------------------------------
    print("\n" + "=" * 80)
    print("WEIGHT STRUCTURE (w1 dominates; reverse-engineer the formula)")
    print("=" * 80)
    # hypotheses: w1 ~ C / something. Inspect w1 * n_blocks, w1*horizon etc.
    idf["w1_x_nb"] = idf["w1"] * idf["n_blocks"]
    idf["w1_x_horizon"] = idf["w1"] * idf["horizon"]
    print(idf[["instance", "n_blocks", "n_bays", "w1", "w2", "w3",
               "w1_x_nb", "w1_x_horizon"]].to_string(index=False))
    # is w1 a function of n_blocks * horizon (so w1 * max_tardiness ~ const)?
    # max possible single-block tardiness ~ horizon; total ~ n_blocks*horizon
    print("\nw1 * n_blocks * horizon (test for constant 'budget'):")
    prod = idf["w1"] * idf["n_blocks"] * idf["horizon"]
    print(prod.describe())

    # ---- per-block distributions / generation rules --------------------------
    print("\n" + "=" * 80)
    print("PER-BLOCK GENERATION RULES")
    print("=" * 80)
    print("\nslack (due-release-proc) distribution overall:")
    print(bdf["slack"].describe())
    print("frac blocks with slack<0 (intrinsically tardy):", (bdf["slack"] < 0).mean())
    print("frac blocks with slack==0                     :", (bdf["slack"] == 0).mean())

    print("\nn_orient distribution:", bdf["n_orient"].value_counts().to_dict())
    print("n_layers_max distribution:", bdf["n_layers_max"].value_counts().to_dict())
    print("multi_layer fraction:", bdf["multi_layer"].mean())

    print("\nn_good_bays (bays within 1 of best pref):", bdf["n_good_bays"].value_counts().to_dict())
    print("pref_max distribution:")
    print(bdf["pref_max"].describe())

    # release/due relationship: is due = release + proc + slack with slack from a fixed dist?
    print("\nproc vs workload corr:", np.corrcoef(bdf["proc"], bdf["workload"])[0, 1])
    print("foot_area vs workload corr:", np.corrcoef(bdf["foot_area0"], bdf["workload"])[0, 1])
    print("foot_area vs proc corr:", np.corrcoef(bdf["foot_area0"], bdf["proc"])[0, 1])

    # ---- per-instance slack regime -------------------------------------------
    print("\n" + "=" * 80)
    print("SLACK REGIME PER INSTANCE (tightness => tardiness pressure)")
    print("=" * 80)
    sg = bdf.groupby("instance")["slack"].agg(["min", "median", "mean", "max",
                                               lambda s: (s < 0).mean(),
                                               lambda s: (s == 0).mean()])
    sg.columns = ["min", "median", "mean", "max", "frac_neg", "frac_zero"]
    sg["k"] = sg.index.str.split("_").str[1].astype(int)
    sg = sg.sort_values("k")
    print(sg.to_string())
    sg.to_csv(os.path.join(OUT, "slack_regime.csv"))

    # ---- bay preference peakedness per instance ------------------------------
    print("\n" + "=" * 80)
    print("BAY PREFERENCE PEAKEDNESS (does the instance dictate assignment?)")
    print("=" * 80)
    pg = bdf.groupby("instance").agg(
        mean_n_good=("n_good_bays", "mean"),
        frac_unique_best=("n_good_bays", lambda s: (s == 1).mean()),
        mean_pref_entropy=("pref_entropy", "mean"),
    )
    pg["k"] = pg.index.str.split("_").str[1].astype(int)
    pg = pg.sort_values("k")
    print(pg.to_string())

    # ---- preference value structure: are prefs ~ area-fit? -------------------
    print("\n" + "=" * 80)
    print("ARE BAY PREFERENCES STRUCTURAL (correlate with bay that fits block)?")
    print("=" * 80)
    # for a few instances, check if argmax pref == bay where block best fits by area
    for name in ["prob_21", "prob_38", "prob_1", "prob_13"]:
        d = load(name)
        bays = d["bays"]
        bay_area = [b["width"] * b["height"] for b in bays]
        match_largest = 0
        match_smallest = 0
        n = len(d["blocks"])
        for blk in d["blocks"]:
            am = int(np.argmax(blk["bay_preferences"]))
            if am == int(np.argmax(bay_area)):
                match_largest += 1
            if am == int(np.argmin(bay_area)):
                match_smallest += 1
        print(f"{name}: argmax-pref==largest-bay {match_largest}/{n}, "
              f"==smallest-bay {match_smallest}/{n}")

    print("\nWrote:", os.listdir(OUT))


if __name__ == "__main__":
    main()
