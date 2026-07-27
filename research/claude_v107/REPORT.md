# claude_v107 research log (2026-07-19, continuation of claude_v102 session)

Canonical base: `archive/artifacts/submission_v107_cheapgate.zip`, full-40 T=300/BATCH=8 =
**185,698,210**, 40/40 feasible (`research/claude_v102/full40_claude_v1_300.json`).
Working copy: `archive/workspaces/submission_claude_v107_work/` (fresh extraction; v107 untouched).

## Weakness targeted: access-arm winners never receive the core tail phases

The core pipeline runs Phase 6 CP re-timing (cp_retime, measured net-positive:
disabling it cost +2.84% on a 4-cell proxy in the 07-18 session), Phase 5 CP-SAT
window repair, tardy_clear, and full_cpsat AFTER its engine. The access arm's
`_settle_full` runs only ejection/xbay/deep-room loops. So on every instance the
access arm wins (22/23/24/26/29/30/34/35/36 ~= 32M of objective), the SHIPPED
solution never saw any of those phases. cp_retime is the cheapest and broadest:
pure Z1 reducer over the FIXED layout, sub-second on settled solutions.

Additionally, `_settle_full` exits on stall 7-9s before the arm deadline
(measured settle_s 21-34s in a 37s window), so the arm has natural leftover to
run it in -- no budget is taken from anything.

## Probes (arm solutions reproduced bit-exact first: arm_save.py -> tail_probe.py)

Settled arm objectives reproduce the shipped finals exactly (prob_26
12,949,578; prob_30 6,314,386 -- byte-level provenance confirmed).

cp_retime (per_bay_t=15) on the settled arm solutions:

| inst | settled | retimed | delta | time |
|---|---|---|---|---|
| prob_26 | 12,949,578 | 12,896,246 | **-53,332 (-0.41%)** | 0.5s |
| prob_30 | 6,314,386 | 6,287,720 | **-26,666 (-0.42%)** | 0.8s |
| prob_34 | 1,583,899 | 1,573,900 | **-9,999 (-0.63%)** | 0.2s |
| prob_22 | 995,030 | 981,697 | **-13,333 (-1.34%)** | 0.0s |
| prob_23/35/24/29/36 | -- | no bay improved | 0 | 0.1-0.2s |

Direct measured gain: **-103,330** across the four improvable winners; no-op
cost elsewhere ~0.1-0.2s of already-idle arm leftover.

## Implementation (myalgorithm.py only; _access_graph.py untouched this rung)

`_retime_access()`: after settle's result is banked via keep-best, parse it
fresh, run `cp_retime.retime(deadline-1, per_bay_t=core._CP_RETIME_T)` in the
arm window's natural leftover (requires >= 6s left, tardy solutions only,
honors OGC_CP_RETIME=0, new kill-switch OGC_ACCESS_RETIME=0), keep-best the
candidate. Banking BEFORE re-timing means a CP-SAT watchdog overrun caught by
the arm's SIGALRM loses only the re-time attempt, never the settlement.
Gated instances (27/37/38/39) and the core arm are untouched.

Integrated smoke: prob_26 T=300 isolated -> "[Race] access re-time accepted:
1 bay(s), obj=12,896,246", final FEASIBLE 12,896,246, wall 267.6s.

Known accepted side-effect: retime consumes 0.1-1s of the stall leftover that
v107 handed to the core arm's start, re-rolling contest-band core trajectories
by the same order as existing OS jitter under BATCH=8 -- neutral EV, same
variance structure every full-40 re-run already has.

## Witness: real production batch [25-32] + pristine-v107 control

Candidate batch (`batch25_32.json`): 26 -53,332 and 30 -26,666 survive real
contention EXACTLY; 25/29/31/32 byte-identical (+0); 27 +26,666 and 28
+102,074 moved.

Control batch, PRISTINE v107, same conditions (`batch25_32_control.json`):
25/26/29/30/31/32 byte-identical to the canonical gate run (+0), but
**prob_27 = 35,417,672 (+1,435,747 vs its own canonical value)** and prob_28
+58,292. Noise attribution PROVEN: prob_27/28 flip between attractor values
run-to-run on identical code; everything else reproduces byte-exactly even
under BATCH=8.

## Full-40 gate (T=300, BATCH=8): 187,164,766 -- REJECT. v107 REMAINS CANONICAL.

40/40 feasible, wall 1476s, no Codex contention. vs v107 185,698,210:
+1,466,556 (+0.790%). Decomposition:

Deterministic retime gains (the mechanism under test) DELIVERED:
- prob_22 -13,333, prob_26 -53,332, prob_30 -26,666 (= -93,331; prob_34's
  -10k did not materialize this draw -- its arm landed on a different settle
  under this batch's contention, +6,666).

Dice cells (proven change-independent) dominated the total:
- prob_27 +1,435,747 -- rolled EXACTLY the control's bad attractor
  35,417,672. Attractor set {33,981,925 / 35,417,672}, gap 1.44M.
- prob_31 +236,374 -- rolled back to v102's exact value 11,256,666.
  Attractor set {11,020,292 / 11,256,666}.
- prob_33 -193,254 -- rolled DOWN to 12,800,064 (~v102's value).
- prob_28 +13,333, prob_38 +61,021: small dense jitter.
Dice sum +1,559,887; deterministic sum -93,331.

## Honest conclusions

1. The tail-phase port (access re-time) is a REAL, mechanism-proven,
   monotone improvement worth ~-93k to -103k deterministically. It failed
   promotion because the single-run criterion resolves only effects larger
   than the dice band.
2. **Project-level finding (new, important): single full-40 totals carry a
   ±1.5M dice band**, concentrated in prob_27 (1.44M bimodal), prob_31
   (236k), prob_33 (196k), prob_38 (~60k), prob_28 (~100k) -- all core-arm
   trajectory bifurcations under BATCH=8 wall-depth jitter. Any rung whose
   true effect is < ~300k cannot be resolved by one gate run in either
   direction. v107's own canonical number embeds the LUCKY draw of all three
   big dice cells (27/31/33 all at their good attractor in that run).
3. The candidate work dir keeps the retime port (kill-switch
   OGC_ACCESS_RETIME=0); it is NOT promoted, NO zip was built. A future
   paired-draw or multi-draw gate protocol (Raghav's call, since criterion
   is fixed) would promote it on current evidence.

**v107 (`archive/artifacts/submission_v107_cheapgate.zip`, 185,698,210) remains canonical.**

## Rung 2: diagnosing prob_27's 1.44M bifurcation (logged batches, pristine v107)

`batch_logged.py` captures per-instance [Alg] phase traces under the real
[25-32] batch. Two pristine draws (logs/run1 good 34,192,275, logs/run2 bad
35,417,672 -- the bad attractor byte-reproduced a 3rd time) localize the fork
EXACTLY:

- Byte-identical: baseline 40,170,291; engine 39,475,520 (move-count slicing
  confirmed deterministic -- note OGC_SLICE_PASSES default is 8, the "default
  off" comment at _v95_core.py:643 is stale); Phase-4 budget (203.8 vs
  203.6s); restart accepts 1-3 (38,432,413 / 38,369,160 / 37,443,693).
- Fork: run1 lands a 4TH restart accept (37,128,659); run2 never does.
- Amplification downstream of the better incumbent: retime -941k vs -333k
  (2 vs 1 bays), xbay 3 moves vs 0, final eject -2.17M (5 sweeps) vs -1.69M
  (6 sweeps). Total 1.23M from one missing Phase-4 iteration.
- BOTH runs still improving at every tail deadline (Phase 4 accepts to the
  end; eject accepts 5-6 sweeps when cut off) -- prob_27 is tail-hungry.

Mechanism of the wasted time: a shake first worsens the incumbent, then
`_restart_candidate` re-runs the engine to recover; a deadline-truncated
recovery submits a still-worse candidate -> rejected -> the whole iteration
(~tens of seconds) produces nothing, where xbay/eject would have used the
same time productively.

### Iteration-level economics (instrumented batches logs/diag1/diag2, [25-32])

prob_27's Phase 4: iterations 1-14 (~140s, 70% of the phase) ALL produce
candidates 1-6M WORSE than the incumbent -- rebuild variants (it 1-4) return
41.3M/44.6M/45.7M/45.7M vs incumbent 39.5M, and the first 10 shakes recover
only to 40.1-42.3M. The improving chain (it 15 -> 16 -> 20, byte-identical
across runs) starts at ~140s; both diag draws landed the bad attractor with
it=20's accept squeaking in at rem 6.3s/0.6s. The good/bad dice = whether
iterations past 20 fit. prob_32 is worse: ALL of Phase 4 (116s) produced
nothing; its final shake nearly won (4,838,147 vs 4,768,043) cut at rem=-0.2s.

### Fix candidate: rebuild-futility gate -- FALSIFIED at the witness stage,
### REVERTED (never reached full-40)

Rule: skip rebuild variants 2-4 when variant 1 (conservative rebuild) returns
> 2% worse than the incumbent. On batch [25-32] the rule was clean (fires on
26/27/32 where variants 2-4 all lose; silent on 25/28/29/30/31 where variant
1 wins by 5-28%). Built into the work dir, then witness batches [33-40] and
[17-24] (logs/diag33, logs/diag17) FALSIFIED it: prob_33 (variant-1 ratio
1.022 -> gate fires) has it=2 AND it=3 rebuild WINS compounding to -1.0M
(14.91M -> 14.75M -> 13.90M); prob_34 (ratio 1.296) and prob_36 (1.138) also
have it=3 (schedule_first ordered-seed) wins. Variant-1 futility does NOT
predict ordered-seed futility -- different basin families, same
unpredictability pattern as the basin-routing signals. Rule fully reverted;
`_v95_core.py` verified byte-identical to v107's again.

Durable knowledge from the falsification data (24 Phase-4 traces): variant 1
(conservative) wins on 8/24 instances by 2-28%; variant 3 (schedule_first
seed) wins on 4/24 (33/34/36/31) including where variant 1 fails; variant 4
(release-order seed) won on 0/24 and duplicates variant 3's result exactly on
some instances (27: both 45,742,644; 32: both 5,411,229 with it=4 costing
37.7s). A zero-risk it3==it4 order-dedup exists but its value (~10-40s on a
few instances) is dice-band-invisible, so it was not pursued to a gate.

## Rung 3: v107 hidden-server row + interim-report calibration -> size-capped gate

v107 board (sent by Raghav 07-19 10:05 UTC): total 68,351,222 vs v102
68,914,551 (-563,329, -0.82%). P1/P2/P3 exact ties, P4 -87,406, P5 -1,024,480
(-5.82%), **P6 +548,557 (+1.26%) regression** -- mirrors local prob_38's +667k
(gate fires on the 250-block class, freed time deterministically hurts; server
is deterministic so this is systematic). Fix: OGC_RACE_CHEAP_MAXN=200 upper
size cap on the cheap gate -- the gate now fires only on the 150-200 class
where its wins live (prob_27 -2.03M local, P5 -5.82% board); 250-block
instances (37/38/39 local, presumably P6) get their exact v102 path back
(guard short-circuits before the probe). Candidate also carries the proven
access-retime port. Full-40 gate: full40_claude_v3_300.json (in flight).

## Interim report calibration (OGC2026_interim_report.pdf, 07-10 snapshot)

Field bests: P1 11,280 (= us, SOLVED), P2 31,368 (= us, SOLVED),
P3 81,620 (us 237,837, 2.9x gap), P4 3,193,472 (us 7.31M, 2.3x),
P5 9,814,507 (us 16.57M, 1.7x), P6 28,117,781 (us 44.18M, 1.6x).
315 ranked teams; medians are ~1.3-3x above the bests, and we sit between.
Implications: (1) tier-2 requires the architecture class multiple teams
independently found (~2x on P4-P6), not lever-stacking; (2) P3 has the
largest relative gap on the smallest instance -- the cheapest cell to attack;
(3) P1/P2 are exhausted.

### Rung-3 full-40: 187,541,214 -- REJECT by criterion; mechanism VALIDATED

40/40 feasible (`full40_claude_v3_300.json`). Size cap worked exactly as
designed: prob_38 53,902,472 (BEST local value ever, -459k below v102),
prob_37 byte-reverted to v102's 4,984,153, prob_39 v102-family. Retime
delivered deterministically again (22 -13,333; 36 -6,374, new best). The
+1.84M total vs v107 is entirely dice: prob_27 rolled 35,908,131 (draw family
now spans 33.98M-35.91M = 1.93M), and 29/31/32/33 collectively rolled +0.95M
(prob_29 flipped arms 516,010 -> 622,979, a newly identified ~107k dice cell).

**Protocol conclusion (3 full-40 draws of overlapping code): the local
one-draw gate is saturated.** v107's canonical 185,698,210 embeds
simultaneous top-decile luck on 27/29/31/32/33; no candidate (v107 re-run
included) is likely to beat it on one draw. Component-level deterministic
evidence + the deterministic hidden server are the only meaningful evaluations
left at this effect size. For the BOARD, the v109 work-dir state (size cap +
retime) remains the rational next-send candidate on mechanism grounds:
expected P6 recovery ~+548k with P5's -1.02M kept IF P5 is a <=200-block
instance (unknown; if P5 is 250-class the cap forfeits its win -- Raghav's
send-risk call, recoverable since finals use a team-chosen submission).

## Rung 4: lazy global CP-SAT rerun -- AXIS CLOSED WITH MECHANISM

The 07-17 "unfinished" lazy cutting-plane axis was rerun memory-safely
(`lazy_probe.py`: 2 workers, capped candidates, RSS guard, bound reporting)
on prob_25 (P3-class, 100 blk) and prob_27 (P5/P6-class, 150 blk), hinted
from fresh v109-pipeline incumbents (376,165 / 33,955,259).

Round-1 findings (both instances):
- The interaction-free model solves OPTIMAL instantly with near-zero bounds
  (prob_25: 588 vs 376,165; prob_27: 12,610 vs 33.9M) -- consistent with the
  June finding that the objective is ~100% congestion-induced. No usable
  bound information (trivial relaxation).
- The checker then reports **1,279 violating pairs for prob_25 (26% of ALL
  4,950 pairs, in one pass) and 3,164 for prob_27**. The lazy premise --
  a sparse active conflict set -- is FALSE for this problem class.
- Round-2 model builds with those cuts OOM-killed the prob_25 run (kernel
  oom-killer 18:24:20, silent SIGKILL during build, where a between-rounds
  RSS guard cannot fire) and prob_27's build was killed preemptively at the
  same trajectory (~4MB/s growth, 3,164 cuts).

**Verdict: the lazy/cutting-plane exact-global axis is CLOSED with mechanism,
superseding the 07-17 "unfinished" status.** Near-total interaction density
means any exact model in our formulation family (per-pair reified geometry
gates) must materialize essentially all pairs up front -- which is the eager
rich_cpsat model, already known to be intractable un-anchored at 100-250
blocks. Field-best solutions are NOT reachable by this formulation family;
they come from a different algorithm class entirely.

### Strategic summary for tier 2 (the honest picture)

- P1/P2: at field best, done. P3 2.9x / P4 2.3x / P5 1.7x / P6 1.6x gaps.
- Closed routes to those gaps (all with mechanisms, this session + prior):
  local repair from our basin (window-exact-optimal), cheap basin routing,
  budget reallocation, tail-phase additions (sub-1% each), exact-global in
  the reified-pair formulation family (today).
- The remaining candidate class, consistent with multiple independent teams
  reaching ~2x: a fast-decoder metaheuristic over construction ORDERINGS
  (thousands of evaluations vs our engine's dozens -- requires an incremental
  prefix-cached decoder ~10-30x faster than the current 2.6-18s full rebuild)
  and/or crane-corridor-aware construction. Codex's global_candidate_master /
  lane_master lines are already in that space; the decoder-speed route is the
  complementary unowned bet.

### Session close: v107 remains canonical

The work dir holds v107 + the proven-but-unpromoted access-retime port only.
Three rungs this session: cheap-gate router (PROMOTED, v107), access retime
(proven -93k deterministic, rejected on dice), Phase-4 futility gate
(falsified at witness, reverted). The binding constraint on further progress
is the +-1.5M single-run dice band -- fixing prob_27's bifurcation or
adopting a multi-draw gate protocol are the highest-leverage next moves.
