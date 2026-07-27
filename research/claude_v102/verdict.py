"""Promotion verdict: candidate full-40 vs canonical v102 (187,178,918)."""

from __future__ import annotations

import json

RD = "/home/Yatsuiii/ogc2026/research/claude_v102"
CAND = f"{RD}/full40_claude_v1_300.json"
V102 = "/home/Yatsuiii/ogc2026/dev/full40_v102_router_300.json"
GATED = {"prob_27", "prob_37", "prob_38", "prob_39"}


def main() -> None:
    cand = json.load(open(CAND))
    v102 = json.load(open(V102))
    keys = sorted(cand, key=lambda s: int(s.split("_")[1]))
    tot_c = tot_v = 0.0
    w = t = losses = 0
    rows = []
    for k in keys:
        c, v = cand[k]["obj"], v102[k]["obj"]
        feas = cand[k]["feasible"]
        if c is None or not feas:
            print(f"INFEASIBLE: {k}")
            continue
        tot_c += c
        tot_v += v
        d = c - v
        if abs(d) < 0.0005 * v or d == 0:
            t += 1
            tag = "tie"
        elif d < 0:
            w += 1
            tag = "WIN"
        else:
            losses += 1
            tag = "LOSS"
        g = " <GATED>" if k in GATED else ""
        rows.append((d, f"{k:8} {c:>13,.0f} vs {v:>13,.0f}  {d:>+12,.0f} {tag}{g}"))
    for d, line in sorted(rows):
        if abs(d) > 500:
            print(line)
    feas_n = sum(1 for k in keys if cand[k]["feasible"])
    print(f"\nfeasible {feas_n}/40   W/T/L = {w}/{t}/{losses}")
    print(f"candidate = {tot_c:,.0f}")
    print(f"v102      = {tot_v:,.0f}")
    print(f"delta     = {tot_c - tot_v:+,.0f} ({(tot_c / tot_v - 1) * 100:+.3f}%)")
    print("PROMOTE" if (feas_n == 40 and tot_c < 187_178_918) else "REJECT")


if __name__ == "__main__":
    main()
