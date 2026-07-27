"""
Part 4 -- geometry analysis.

Is the problem geometry-dominated or timing-dominated, and where is the
packing slack? Looks at orientation flexibility (does rotating help packing?),
footprint fill ratio (concavity = wasted space), layer structure (drives the
crane sweep), and a packability proxy.
"""
import os

import pandas as pd

from ogc_lib import all_instance_names, load, orient_geom

OUT = os.path.join(os.path.dirname(__file__), "statistics")


def main():
    rows = []
    inst_rows = []
    for name in all_instance_names():
        d = load(name)
        bays = d["bays"]
        for bid, blk in enumerate(d["blocks"]):
            geoms = [orient_geom(o) for o in blk["shape"]]
            foot = geoms[0]["foot_area"]
            bboxes = [(g["bbox_w"], g["bbox_h"]) for g in geoms]
            # distinct footprint shapes (by sorted bbox dims rounded)
            shapes = {(round(min(w, h), 1), round(max(w, h), 1)) for w, h in bboxes}
            aspects = [max(w, h) / max(1e-9, min(w, h)) for w, h in bboxes]
            fill = geoms[0]["fill_ratio"]
            nl = max(g["n_layers"] for g in geoms)
            rows.append({
                "instance": name, "block_id": bid,
                "foot_area": foot,
                "n_orient": len(geoms),
                "n_distinct_bbox": len(shapes),
                "min_aspect": min(aspects),
                "max_aspect": max(aspects),
                "fill_ratio": fill,
                "n_layers": nl,
                "thinness": min(min(w, h) for w, h in bboxes),  # smallest dim achievable
                "bulk": min(max(w, h) for w, h in bboxes),       # smallest achievable long side
            })
        df_i = pd.DataFrame([r for r in rows if r["instance"] == name])
        inst_rows.append({
            "instance": name,
            "mean_fill": df_i["fill_ratio"].mean(),
            "frac_concave": (df_i["fill_ratio"] < 0.85).mean(),
            "mean_n_distinct_bbox": df_i["n_distinct_bbox"].mean(),
            "frac_rotatable": (df_i["n_distinct_bbox"] > 1).mean(),
            "mean_min_aspect": df_i["min_aspect"].mean(),
            "frac_multilayer": (df_i["n_layers"] > 1).mean(),
            "mean_layers": df_i["n_layers"].mean(),
            # packability proxy: footprint vs bay -- big blocks relative to bay are hard
            "max_foot_vs_bay": df_i["foot_area"].max() / (bays[0]["width"] * bays[0]["height"]),
        })
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "geometry_blocks.csv"), index=False)
    idf = pd.DataFrame(inst_rows)
    idf["k"] = idf["instance"].str.split("_").str[1].astype(int)
    idf = idf.sort_values("k")
    idf.to_csv(os.path.join(OUT, "geometry_instances.csv"), index=False)

    print("=" * 90)
    print("ORIENTATION FLEXIBILITY (can rotating a block change its footprint bbox?)")
    print("=" * 90)
    print("distinct-bbox count distribution over all blocks:",
          df["n_distinct_bbox"].value_counts().sort_index().to_dict())
    print(f"fraction of blocks with >1 distinct bbox (rotation matters): "
          f"{(df['n_distinct_bbox'] > 1).mean():.2%}")
    print(f"mean orientations: {df['n_orient'].mean():.1f}; "
          f"mean distinct bbox: {df['n_distinct_bbox'].mean():.2f}")
    print(f"\nfill_ratio (footprint/bbox) distribution: "
          f"min={df['fill_ratio'].min():.2f} median={df['fill_ratio'].median():.2f} "
          f"mean={df['fill_ratio'].mean():.2f}")
    print(f"fraction concave (<0.85 fill): {(df['fill_ratio'] < 0.85).mean():.2%}")

    print("\n" + "=" * 90)
    print("PER-INSTANCE GEOMETRY")
    print("=" * 90)
    with pd.option_context("display.width", 200, "display.float_format", lambda x: f"{x:.3f}"):
        print(idf.drop(columns=["k"]).to_string(index=False))


if __name__ == "__main__":
    main()
