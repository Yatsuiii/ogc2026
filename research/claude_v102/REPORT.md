# claude_v102 research log (started 2026-07-19)

Canonical base: `archive/artifacts/submission_v102_router.zip`, full-40 T=300/BATCH=8 = **187,178,918**,
40/40 feasible (`dev/full40_v102_router_300.json`). Working copy extracted to
`archive/workspaces/submission_claude_v102_work/` (isolated, never modifies the zip or other trees).

## Starting analysis (from canonical records, no new runs)

Per-instance v102 vs v99 vs hybrid189 (all measured full-40 T=300/BATCH=8 records):

- Oracle (per-instance min over the three) = 183,555,618, i.e. v102 leaves ~3.62M on
  the table vs solutions its own components have already produced under identical
  conditions.
- The gap is concentrated: prob_27 +2,009,490, prob_33 +1,110,232, prob_31 +272,317
  vs hybrid189 (zero-access-footprint full-budget core). Everything else is noise-level
  (< 110k each, mostly small instances).
- prob_38 shows the router CAN fix this class: v102 54,361,641 vs h189 54,448,929
  (v102 slightly better) — presumably because prob_38 hits the rung0/baseline >= 0.90
  skip gate, so its access footprint is construction-only.

## Mechanism hypothesis H1 (to verify before building anything)

On prob_27/31/33 the polished rung-0 objective is below 0.90 x greedy-baseline (the
greedy baseline is weak on dense instances, so beating 0.90x of it is easy), the skip
gate does NOT fire, the arm burns its full ~99s window (construct + polish + settle),
the settled access result still loses to the core arm, and the core arm is starved by
~100s exactly on the class where core convergence needs the full budget
(measured prob_38 core curve: 55.21M@206s, 55.06M@250s, 54.45M@290s).

The 0.90 threshold compares rung0 against the WRONG reference: the greedy baseline,
which core's full pipeline typically improves by 20-40% on dense instances. A rung0 at
0.85x baseline is still hopeless against core's final, yet v102 settles it anyway.

Verification: instrumented stage probe (`stage_probe.py`) replicating the v102 router's
exact access-arm sequence and budgets, logging per-stage times/objectives, run isolated
per instance.

## Experiments

### E1: stage probes (isolated, T=300 budget arithmetic identical to v102)

`stage_probe.py` replays the router's exact pre-core stages and logs each stage.

- **prob_27 (150 blk, 2 bays): H1 FALSE here.** ratio = 0.956 -> settle SKIPPED.
  Footprint = 37.5s construct + 9.5s polish = 47s (+3.1s reusable baseline).
  Core got ~250s in v102 and produced 36.0M vs h189's 300s-core 34.0M. So the
  prob_27 loss is a core-timelimit effect (250 vs 300), not wasted settle.
  Note v99 (~205s core) got 35.4M -- better than v102's 250s core -- so
  per-instance budget response is non-monotone (trajectory roulette); only the
  full-budget h189 value is systematically better.
- **prob_33 (200 blk, 3 bays): H1 TRUE here.** ratio = 0.759 -> settle FIRED.
  Footprint = 58s construct (hit its cap) + 9.6s polish + 28.4s settle = 101s.
  Settled access = 13.32M, LOST to v102's core-arm 12.80M; h189 300s core =
  11.69M. Full ~100s wasted on the losing arm.

Mechanism differs per instance but the remedy is shared: decide the basin BEFORE
the expensive rung-0, not after it.

### E2: cheap discriminator probe (`cheap_probe.py`)

BEAM=1/FRONTIER=1/CHOOSE=1/PLACE_BRANCH=1/LOOKAHEAD=0 EDD construct. Cost is
~0.4s on 100-block instances (vs 37-58s for rung-0). Results (`table.json`):

- As a STANDALONE separator, cheap ratio is DEAD in the contest band: access
  wins 26 (0.838) / 23 (0.842) / 32 (0.732) interleave with core wins 31
  (0.706) / 33 (0.769) / 28 (0.748) / 40 (0.602).
- BUT the top band looks clean so far: every ratio >= 0.90 instance with
  meaningful objective (27: 1.095, 37: 1.003, 38: 0.964, 39: 1.012, 21: 1.724,
  25: 0.909) is core-basin or near-tie; the highest known access win in the
  >= 150-block class is 26 at 0.838. A conservative >= 0.90-0.96 cheap gate,
  applied only when n_blocks >= 150 AND baseline_obj is large (so smalls keep
  exact v102 behavior), routes 27/37/38/39 to near-full-budget core.

### E1b: more stage probes (mechanism + ground truth)

- prob_31 (200/4): ratio 0.681 -> settle FIRED, 99s footprint, settled
  11,875,045 LOST to v102 core 11,256,666 (h189: 10,984,349). H1 waste.
- prob_26 (150/3): ratio 0.682, settled 12,949,578 == v102 final exactly ->
  ACCESS owns it. Ratio identical to prob_31's: the current rung0/baseline
  gate CANNOT separate the contest band even in principle.
- prob_30 (150/2): ratio 0.460, settled 6,314,386 == v102 final -> ACCESS.
  Very low ratio band (<= ~0.55) may mean "access dominant".
- prob_38 (250/3): ratio 0.942 -> skip fired, but construct+polish still cost
  76s (construct hit its 58s cap + 17.6s polish). A cheap early gate recovers
  ~65s even on already-skipping instances.

### E3: engine-slope probe (`engine_slope.py`), 21-40 — contest band is
### UNRESOLVABLE by cheap dynamic signals (v2 KILLED before build)

Hypothesis "access wins where the engine stalls early" is FALSE: access wins
prob_24/30/35 have the LARGEST 30s engine slopes (0.46/0.32/0.60) while core
wins prob_27/39 have the smallest (0.017/0.046). Slope confuses "baseline is
sloppy" with "schedule-bound". Combined signal cheap_obj/engine30_obj fails
too: core-wins 31/33/40 land at 0.90/0.97/0.96 interleaved with access-wins
26/35 at 0.98/1.01. Conclusion: within the contest band (cheapR ~0.60-0.86)
no cheap probe separates the basins -- the v102 run-both-keep-best design is
correct there, and prob_31/33's ~1.4M oracle gap is not reachable by routing.
Recorded as a kill; do not retry threshold variants on these signals.

### Ground truth (stage probes, 15 instances so far)

Access arm OWNS v102's final (settled == final exactly): 22, 23, 24, 26, 29,
30 (+34 where isolated access 1,583,899 actually beats v102's 1,603,897).
Core owns: 21, 25, 27, 28, 31, 32, 33, 38. Notables:
- prob_22 is access-owned with cheapR 1.0044 -> the n_blocks >= 150 guard is
  what saves it from the gate. Do not remove that guard.
- Highest access-owned cheapR among gate-eligible (blk >= 150, base >= 1e6)
  instances: prob_34 at 0.855. Gate threshold 0.92 sits in the empty
  0.855-0.964 band (0.964 = prob_38, lowest core skip target).

### Candidate v1 BUILT: cheap-gate router (`archive/workspaces/submission_claude_v102_work/`)

Change surface vs v102 (verified by full-tree diff): additive
`probe_construct()` + `_PROBE_RUNG` in `_access_graph.py`; in
`myalgorithm.py` the access arm is extracted verbatim into `_access_arm()` and
a new `_obvious_core_basin()` gate runs before it (env: OGC_RACE_CHEAP_GATE=1,
OGC_RACE_CHEAP_SKIP=0.92; guards n_blocks >= 150 AND baseline_obj >= 1e6;
15s SIGALRM backstop; any gate failure falls through to the exact v102 path).
Fires on 27/37/38/39 only. Smokes: prob_27 T=120 gate fires, core-only,
feasible; prob_26 T=130 gate declines, access+settle runs, feasible; prob_2
gate-ineligible silent, feasible.

Cost side-effect accepted: on gate-eligible non-skip instances (26/28/29/30/
31/32/33/34/35/40 + set-1 6/18/20) the probe consumes ~0.5-3s that comes out
of the core arm's remainder; harmless on access-owned instances (core arm
discarded), noise-level on the rest.

### Final ground truth (all 20 stage probes, `table.json`)

Access-owned v102 finals: 22, 23, 24, 26, 29, 30, 34, 35, 36 (settled ==
final, or better isolated). Core-owned: 21, 25, 27, 28, 31, 32, 33, 37, 38,
39, 40. Gate (0.92/150blk/1e6/z1frac>=0.5) fires on exactly {27, 37, 38, 39} --
all core-owned, zero misroutes on the training set. Measured v102 arm
footprints on the four: 47s (27), ~83s (37), 76s (38), ~88s (39) -- 37/39 hit
the 58s construct cap despite passing the old skip gate, so the recovery is
larger than first estimated (~300s of core time returned across the four).

Guard added after composition analysis: gate requires baseline w1*Z1 fraction
>= 0.5. All four targets are 0.87-0.98 at baseline; prob_22 (the only known
high-ratio access win) is 0.03 -- a hidden LARGE preference-bound instance now
cannot be misrouted no matter its probe ratio.

Mechanical check at real budget: prob_39 isolated T=300 -> gate fires, core
receives 282s (vs ~194s under v102's arm), feasible, wall 291s. (Isolated
objective 18,792,912 is NOT comparable to batch records -- mechanics only.)

### Full-40 gate (T=300, BATCH=8, PYTHONHASHSEED=0): **PASSED -- PROMOTED**

Preconditions verified: Codex global_candidate_master processes exited, load
1.68 at launch; per-minute load sampling (`full40_load_log.txt`) shows
codexmaster=0 for the entire run (only our own BATCH=8 load, matching the
canonical v102 record's conditions). Wall 1478s.

**Candidate = 185,698,210 vs v102 = 187,178,918: -1,480,708 (-0.791%),
40/40 feasible. W/T/L = 4/32/4.** Result: `full40_claude_v1_300.json`.

Per-instance deltas > 500 (gated instances marked):
- prob_27  -2,032,870  WIN  <gated>  (33,981,925 -- matches/beats h189's
  full-budget core 34,005,305; the predicted mechanism delivered in full)
- prob_31    -236,374  WIN   (ungated contest-band drift, favorable)
- prob_28    -102,074  WIN   (ungated drift)
- prob_34      -6,666  WIN
- prob_39      +3,604  tie  <gated>
- prob_40     +12,576  LOSS  (ungated drift)
- prob_37     +17,843  LOSS <gated>  (5,001,996 == h189's value exactly --
  gated instances now reproduce the full-budget-core trajectory)
- prob_33    +196,277  LOSS  (ungated drift; net ungated drift is -136k)
- prob_38    +666,976  LOSS <gated>  (55,028,617; the freed 76s moved the
  trajectory unfavorably this draw -- still better than v99's 55,209,635.
  NOT special-cased away: excluding 38 by raising the threshold to 0.97
  would be tuning against a single roulette draw.)

Mechanism summary: the gate returns 47-88s of access-arm footprint to the
core arm on exactly the four instances where the access arm never wins, and
the gated instances now land on (or beat) the full-budget-core h189
trajectory. prob_27 alone repays the whole bet; prob_38's giveback is the
cost of trajectory roulette, bounded by keep-best safety.

### Artifact

**`archive/artifacts/submission_v107_cheapgate.zip`** (repo root), sha256
`dec1f70a3a4c3b690ce8f8f112a4e4bea0ac8d6f7d18975e02f99c6086753902`.
File set identical to v102; exactly two files differ: `_access_graph.py`
(additive probe_construct) and `myalgorithm.py` (gate + verbatim arm
extraction). Verified from clean extraction: all files compile, import OK,
quick prob_1 run feasible. Not submitted at this point.

New canonical local best: 185,698,210 (supersedes v102's 187,178,918).
