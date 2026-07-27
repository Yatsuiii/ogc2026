"""
Part 2 -- temporal / congestion analysis.

Key question: is tardiness area-bound (too much total footprint) or
packing/crane-bound (shapes cannot tile even when area fits)? And: are
bottlenecks localized to a few (bay, time-window) pairs (=> decomposable)?

We use the preference-argmax assignment as the "natural" assignment, then for
each bay build two demand curves over integer time:
  * mandatory presence: [due-proc, release+proc] -- present in ANY zero-tardiness
    schedule (a true lower bound on simultaneous demand).
  * earliest presence: [release, release+proc] -- present if entered ASAP.
We report peak simultaneous footprint vs bay area (area-LB) and peak count.
"""
import os

import numpy as np
import pandas as pd

from ogc_lib import all_instance_names, load, block_features, mandatory_presence, earliest_presence

OUT = os.path.join(os.path.dirname(__file__), "statistics")
os.makedirs(OUT, exist_ok=True)


def bay_demand_curves(name):
    d = load(name)
    n_bays = len(d["bays"])
    bay_area = [b["width"] * b["height"] for b in d["bays"]]
    horizon = max(b["due_date"] for b in d["blocks"]) + 1

    # per-bay arrays of area demand over time
    mand_area = [np.zeros(horizon) for _ in range(n_bays)]
    early_area = [np.zeros(horizon) for _ in range(n_bays)]
    mand_cnt = [np.zeros(horizon) for _ in range(n_bays)]
    early_cnt = [np.zeros(horizon) for _ in range(n_bays)]

    for blk in d["blocks"]:
        bay = int(np.argmax(blk["bay_preferences"]))
        foot = block_features(blk, n_bays)["foot_area0"]
        mp = mandatory_presence(blk)
        if mp:
            a, b = mp
            mand_area[bay][a:b] += foot
            mand_cnt[bay][a:b] += 1
        a, b = earliest_presence(blk)
        early_area[bay][a:b] += foot
        early_cnt[bay][a:b] += 1

    return n_bays, bay_area, mand_area, early_area, mand_cnt, early_cnt


def main():
    rows = []
    bott_rows = []
    for name in all_instance_names():
        n_bays, bay_area, mand_a, early_a, mand_c, early_c = bay_demand_curves(name)
        # global (all bays summed) and per-bay peaks
        for j in range(n_bays):
            peak_mand = mand_a[j].max()
            peak_early = early_a[j].max()
            rows.append({
                "instance": name, "bay": j, "bay_area": bay_area[j],
                "peak_mand_area": peak_mand,
                "peak_mand_frac": peak_mand / bay_area[j],
                "peak_early_area": peak_early,
                "peak_early_frac": peak_early / bay_area[j],
                "peak_mand_cnt": int(mand_c[j].max()),
                "peak_early_cnt": int(early_c[j].max()),
                # how many time steps mandatory demand alone exceeds bay area
                "mand_overcap_steps": int((mand_a[j] > bay_area[j]).sum()),
                "early_overcap_steps": int((early_a[j] > bay_area[j]).sum()),
            })
        # instance-level bottleneck localization: fraction of horizon where
        # ANY bay's earliest-demand exceeds 70% of its area
        horizon = len(early_a[0])
        busy = np.zeros(horizon, dtype=bool)
        for j in range(n_bays):
            busy |= (early_a[j] > 0.7 * bay_area[j])
        bott_rows.append({
            "instance": name, "horizon": horizon,
            "frac_horizon_busy70": busy.mean(),
            "n_busy_windows": _count_windows(busy),
        })

    df = pd.DataFrame(rows)
    df["k"] = df["instance"].str.split("_").str[1].astype(int)
    df = df.sort_values(["k", "bay"])
    df.to_csv(os.path.join(OUT, "bay_congestion.csv"), index=False)

    bdf = pd.DataFrame(bott_rows)
    bdf["k"] = bdf["instance"].str.split("_").str[1].astype(int)
    bdf = bdf.sort_values("k")
    bdf.to_csv(os.path.join(OUT, "bottleneck_windows.csv"), index=False)

    print("=" * 90)
    print("AREA-LB TEST: does MANDATORY (zero-tardiness core) footprint ever exceed bay area?")
    print("If peak_mand_frac < 1 everywhere, area is NOT the binding constraint -> packing/crane-bound.")
    print("=" * 90)
    g = df.groupby("instance").agg(
        max_peak_mand_frac=("peak_mand_frac", "max"),
        max_peak_early_frac=("peak_early_frac", "max"),
        max_mand_overcap=("mand_overcap_steps", "max"),
        max_early_overcap=("early_overcap_steps", "max"),
        max_peak_early_cnt=("peak_early_cnt", "max"),
    )
    g["k"] = g.index.str.split("_").str[1].astype(int)
    g = g.sort_values("k")
    with pd.option_context("display.width", 200):
        print(g.to_string())

    print("\nSUMMARY:")
    print(f"  instances where mandatory area EVER exceeds a bay's area: "
          f"{(g['max_mand_overcap'] > 0).sum()}/40")
    print(f"  instances where earliest area EVER exceeds a bay's area : "
          f"{(g['max_early_overcap'] > 0).sum()}/40")
    print(f"  max peak_mand_frac across all bays/instances: {df['peak_mand_frac'].max():.2f}")
    print(f"  max peak_early_frac across all bays/instances: {df['peak_early_frac'].max():.2f}")

    print("\n" + "=" * 90)
    print("BOTTLENECK LOCALIZATION (fraction of horizon any bay is >70% full @ earliest)")
    print("=" * 90)
    print(bdf.to_string(index=False))


def _count_windows(busy):
    """Number of maximal contiguous True runs."""
    n = 0
    prev = False
    for v in busy:
        if v and not prev:
            n += 1
        prev = v
    return n


if __name__ == "__main__":
    main()
