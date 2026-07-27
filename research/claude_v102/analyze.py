"""Merge cheap-probe, stage-probe, and canonical full-40 records into one table.

Columns: instance, n_blocks, cheap ratio (cheap construct / baseline), rung0 ratio
(polished rung-0 / baseline, the v102 gate input), v102 skip decision, settled access
objective, v102/v99/h189 finals, and the inferred winning arm in v102.
"""

from __future__ import annotations

import json
import os

RD = "/home/Yatsuiii/ogc2026/research/claude_v102"
DEV = "/home/Yatsuiii/ogc2026/dev"


def load(path):
    with open(path) as fh:
        return json.load(fh)


def main() -> None:
    v102 = load(os.path.join(DEV, "full40_v102_router_300.json"))
    h189 = load(os.path.join(DEV, "full40_v95_hybrid_stableblob_300.json"))

    rows = []
    for i in range(1, 41):
        name = f"prob_{i}"
        row = {"name": name, "v102": v102[name]["obj"], "h189": h189[name]["obj"]}
        cp = os.path.join(RD, f"cheap_{name}.json")
        if os.path.exists(cp):
            c = load(cp)
            row.update(n_blocks=c["n_blocks"], n_bays=c["n_bays"],
                       cheap_ratio=c.get("cheap_ratio"), cheap_s=c.get("cheap_s"),
                       baseline_obj=c.get("baseline_obj"),
                       baseline_cost=c.get("baseline_cost"))
        sp = os.path.join(RD, f"stage_{name}_300.json")
        if os.path.exists(sp):
            s = load(sp)
            row.update(rung0_ratio=s.get("ratio"), skip=s.get("skip_settle"),
                       rung0_obj=s.get("rung0_obj"), settled=s.get("settled_obj"),
                       rung0_s=s.get("rung0_construct_s"),
                       polish_s=s.get("rung0_polish_s"),
                       settle_s=s.get("settle_s"),
                       arm_s=s.get("access_arm_total_s"))
            access_final = s.get("settled_obj") or s.get("rung0_obj")
            if access_final is not None:
                # Winning arm inference: the access arm "owns" the v102 final if its
                # standalone result matches or beats it (small tolerance for drift).
                row["access_final"] = access_final
                row["arm"] = ("ACCESS" if access_final <= row["v102"] * 1.005
                              else "core")
        rows.append(row)

    hdr = (f"{'inst':8}{'blk':>5}{'cheapR':>8}{'r0R':>7}{'skip':>6}"
           f"{'arm':>8}{'v102':>13}{'h189':>13}{'accessF':>13}{'armS':>7}")
    print(hdr)
    for r in rows:
        print(f"{r['name']:8}{r.get('n_blocks', 0):>5}"
              f"{r.get('cheap_ratio') if r.get('cheap_ratio') is not None else '':>8}"
              f"{r.get('rung0_ratio') if r.get('rung0_ratio') is not None else '':>7}"
              f"{str(r.get('skip', '')):>6}{r.get('arm', ''):>8}"
              f"{r['v102']:>13,.0f}{r['h189']:>13,.0f}"
              f"{r.get('access_final', 0):>13,.0f}"
              f"{r.get('arm_s', 0):>7}")

    out = os.path.join(RD, "table.json")
    with open(out, "w") as fh:
        json.dump(rows, fh, indent=1)
    print(f"\nwrote {out} ({sum(1 for r in rows if 'cheap_ratio' in r)} cheap, "
          f"{sum(1 for r in rows if 'rung0_ratio' in r)} stage probes)")


if __name__ == "__main__":
    main()
