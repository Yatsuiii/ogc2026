"""
Part 2b -- is tardiness reassignment-fixable or truly area-infeasible?

Two tightenings of the area lower bound on Z1, both assignment-FREE except where
noted:

  GLOBAL mandatory:  at each time t, sum of footprint of blocks whose
    zero-tardiness core [due-proc, release+proc] covers t, vs TOTAL bay area.
    If this peak < total area, a perfect cross-bay reassignment could (area-wise)
    avoid all tardiness => the lever is cross-bay temporal load balancing.
    If it exceeds total area, tardiness is mathematically unavoidable.

  PREF mandatory (from p2): same but blocks pinned to preferred bay.

The gap between the two = how much the PREFERENCE assignment is "wasting".
"""
import os

import numpy as np
import pandas as pd

from ogc_lib import all_instance_names, load, block_features, mandatory_presence, earliest_presence

OUT = os.path.join(os.path.dirname(__file__), "statistics")


def curves(name):
    d = load(name)
    n_bays = len(d["bays"])
    total_area = sum(b["width"] * b["height"] for b in d["bays"])
    horizon = max(b["due_date"] for b in d["blocks"]) + 1

    g_mand = np.zeros(horizon)
    g_early = np.zeros(horizon)
    # per-bay pref-pinned mandatory for the "wasted" gap
    bay_area = [b["width"] * b["height"] for b in d["bays"]]
    pref_mand = [np.zeros(horizon) for _ in range(n_bays)]

    for blk in d["blocks"]:
        foot = block_features(blk, n_bays)["foot_area0"]
        bay = int(np.argmax(blk["bay_preferences"]))
        mp = mandatory_presence(blk)
        if mp:
            a, b = mp
            g_mand[a:b] += foot
            pref_mand[bay][a:b] += foot
        a, b = earliest_presence(blk)
        g_early[a:b] += foot

    return total_area, bay_area, g_mand, g_early, pref_mand


def main():
    rows = []
    for name in all_instance_names():
        total_area, bay_area, g_mand, g_early, pref_mand = curves(name)
        peak_g_mand = g_mand.max()
        peak_g_early = g_early.max()
        # excess area-time (integral of demand over capacity) for global mandatory
        excess_mand = np.maximum(0, g_mand - total_area).sum()
        # pref-pinned: sum over bays of excess
        pref_excess = sum(np.maximum(0, pref_mand[j] - bay_area[j]).sum()
                          for j in range(len(bay_area)))
        rows.append({
            "instance": name,
            "total_area": total_area,
            "peak_global_mand": peak_g_mand,
            "peak_global_mand_frac": peak_g_mand / total_area,
            "peak_global_early_frac": peak_g_early / total_area,
            "global_mand_overcap_steps": int((g_mand > total_area).sum()),
            "excess_areatime_global": excess_mand,
            "excess_areatime_pref": pref_excess,
            "reassign_headroom": pref_excess - excess_mand,  # what reassignment could recover (area-time)
        })
    df = pd.DataFrame(rows)
    df["k"] = df["instance"].str.split("_").str[1].astype(int)
    df = df.sort_values("k")
    df.to_csv(os.path.join(OUT, "capacity_test.csv"), index=False)

    with pd.option_context("display.width", 200, "display.float_format", lambda x: f"{x:.2f}"):
        print(df[["instance", "total_area", "peak_global_mand_frac",
                  "peak_global_early_frac", "global_mand_overcap_steps",
                  "excess_areatime_global", "excess_areatime_pref",
                  "reassign_headroom"]].to_string(index=False))

    print("\n" + "=" * 80)
    print("VERDICT")
    print("=" * 80)
    truly = df[df["peak_global_mand_frac"] > 1.0]
    print(f"Instances where GLOBAL mandatory area > total capacity "
          f"(tardiness mathematically unavoidable even with perfect reassignment): "
          f"{len(truly)}/40")
    print("  ->", list(truly["instance"]))
    fixable = df[(df["excess_areatime_pref"] > 0) & (df["peak_global_mand_frac"] <= 1.0)]
    print(f"\nInstances where PREF assignment overflows a bay but GLOBAL fits "
          f"(tardiness is REASSIGNMENT-FIXABLE area-wise): {len(fixable)}/40")
    print("  ->", list(fixable["instance"]))
    print(f"\nTotal area-time recoverable by reassignment (sum reassign_headroom): "
          f"{df['reassign_headroom'].sum():.0f}")
    print(f"Mean fraction of pref-excess that is reassignment-recoverable: "
          f"{(df['reassign_headroom'].clip(lower=0).sum() / max(1,df['excess_areatime_pref'].sum())):.2%}")


if __name__ == "__main__":
    main()
