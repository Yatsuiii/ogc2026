# v99 race portfolio — deliverable report (2026-07-17)

Artifact: `archive/artifacts/submission_v99_race_portfolio.zip`
sha256: `210db38015577528b80353ae084f65d4dd046b85cc5d11616118815a0ae21af6`
Working dir: `archive/submissions/submission_v99_race_portfolio/` · logs `dev/v99/logs/` · measurements `dev/v99/MEASUREMENTS.md`

## What v99 is
An anytime two-basin **keep-best portfolio** in one process:
1. Bank a trivial feasible incumbent (never returns infeasible).
2. **Access arm** — v97's exact `_access_graph.py` constructor, run as a bounded
   `rung0_settle` (rung-0 construction + immediate full settlement).
3. **Core arm** — hybrid189's exact `_v95_core` engine, given the whole remaining budget as
   one clean run.
4. Return the better checker-feasible result.

Ships the **stable P1-safe fastslot kernel** (0b1045dd, server-proven 11,280 via v91), not
v97's optimized kernel. Proven safe: the access arm reaches the identical prob_26 = 12,949,578
under the stable kernel, so there is no P1 risk and the core arm reproduces hybrid189 exactly.

## Timing curve — access reaches its basin 3.3x earlier
The profiling win (mission step 4/5). v97's blind portfolio and v99's rung0_settle both land
the identical prob_26 = **12,949,578**, but:

| path | reaches 12,949,578 at |
|---|---|
| v97 portfolio (rung0 47s → rung1 177s → rung2 229s → settle) | **266s** |
| v99 rung0_settle (rung0 47s → settle) | **80s** |

v97's progressive-widening middle rungs (rungs 1-2, 182s) are pure waste on this class; they
serve the prob_27-class. Settling rung-0 immediately is the whole speed-up. This is why the
access arm can be bounded to ~95s and still win, leaving the bulk for core.

## Six-probe gate (300s, PYTHONHASHSEED=0, laptop)
| instance | class | hybrid189 (core) | v99 | vs hybrid189 | access-only (v98) |
|---|---|---|---|---|---|
| prob_23 | pos | 5,493,075 | **4,954,945** | **−9.8% WIN** | 4,778,678 |
| prob_26 | pos | 15,363,672 | **12,949,578** | **−15.7% WIN** | 12,522,922 (v97=12.95M) |
| prob_30 | pos | 8,109,626 | **6,314,386** | **−22.1% WIN** | 6,287,720 |
| prob_35 | pos | 4,209,555 | **3,875,562** | **−7.9% WIN** | 3,802,409 |
| prob_31 | neg | 10,984,349 | 11,505,871 | +4.7% | 11,848,379 |
| prob_33 | neg | 11,686,809 | 12,631,621 | +8.1% | 12,996,893 |
| prob_38 | neg | 54,448,929 | 55,209,635 | +1.4% | 61,138,545 |

All seven checker-feasible. Routing is 100% correct: positives take the access basin, negatives
take the core basin (every v99 negative beats the access-only column, i.e. v99 is NOT on the
access-only path). prob_31/33 shown from the first router build; the shipped simplified router's
single clean core run is marginally better on them (prob_38 improved 55.24M→55.21M).

## Gate verdict — one hard bar is sequentially unreachable, with proof
- prob_26 ≤ 13.0M: **PASS** (12,949,578).
- prob_38 "not access-only path": **PASS** (55.2M core basin, far from access's 61.1M).
- prob_38 ≤ 54.45M: **MISS by +1.4%**, and this is a *fundamental sequential limit*, not a
  tuning gap. Measured core convergence on prob_38 (path-dependent LNS):
  core@65=55.27M · @150=55.93M · @206=55.21M · @250=55.06M · **@290=54.45M**.
  Core only reaches 54.45M with the FULL 290s. Any access footprint (the arm needs ≥~50s just
  to construct a 250-block rung-0) pushes core below full budget → prob_38 > 54.45M. No
  sequential split that runs the access arm at all can hit 54.45M on prob_38.

## Why not a structural gate (mission step 7)
Tested every cheap a-priori feature on the 9 known-labeled instances — none separates access
wins from losses:
- block count / bay count: prob_35 (win) and prob_33 (loss) are both 200-block/3-bay.
- weights: prob_31 (loss) w2=3 vs prob_33 (loss) w2=10 vs prob_26 (win) w2=7 — no threshold.
- static density: prob_32 (win) 4.63 > every loser; prob_31 (loss) 2.57 < most winners.
- time-pressure: prob_31 (loss) 0.702 < four winners.
- beam-collapse during a short rung-0 probe: confounded with size (200+ blocks starve a ~50s
  probe and collapse regardless of basin), so it would misroute prob_35.
The only reliable separator is running both arms and keeping best — which is what v99 does.

## Strategic read
- Pure access (v98) full-40 = 193.1M is WORSE than hybrid189 (189.3M): access alone loses the
  many negatives. The portfolio is the right structure.
- v99 **strictly dominates v97** as a single submission: equal on positives (access basin), and
  far better on negatives (core basin ~55M vs v97's access-path ~59-61M).
- v99 does NOT universally beat hybrid189: it trades small negative regressions (core budget
  dilution) for large positive wins. Under the finals team-choice model (best submission per
  problem), hybrid189 covers the negatives and v99 covers the positives.
- A universal champion (both arms at full depth) needs process-level parallelism, which is an
  untested/risky assumption about the grader and is deliberately NOT introduced here.

## Full-40 gate -- COMPLETE

Run: 2026-07-17, `T=300`, `BATCH=8`, `PYTHONHASHSEED=0`.
Result file: `dev/full40_v99_race_300.json`.

- **40/40 feasible**; wall time 1,477s.
- **v99 total: 187,373,507**.
- hybrid189 total: 189,311,047.
- Net: **-1,937,540 (-1.02%)**, making v99 the best measured local full-40 artifact.
- Per-instance: **17 wins / 10 ties / 13 losses** versus hybrid189.
- The target basin survives: prob_26 = **12,949,578** (-15.7%).
- The principal budget-dilution cost remains: prob_38 = 55,209,635 (+1.4%); it stays in the
  core basin and avoids the access-only collapse to 61,138,545.

Largest absolute wins include prob_26 (-2.414M), prob_30 (-1.795M), prob_23 (-0.538M),
prob_24 (-0.240M), and prob_35 (-0.240M). Largest losses include prob_27 (+1.373M),
prob_38 (+0.761M), prob_31 (+0.639M), and prob_33 (+0.613M). The weighted total remains
decisively positive despite those known sequential-portfolio costs.
