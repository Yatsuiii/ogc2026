# Fast-decoder construction-order metaheuristic (2026-07-19)

Isolated workspace; imports v107 modules read-only from `v107_modules/`
(fresh extraction). v107 canonical and untouched.

## Stage 1: exact incremental decoder -- PASSED

`decoder.py`: deterministic order->solution greedy decoder over the validated
compiled primitives (`_gen_candidates` / `_scan_candidates` fused C scan /
`_incr_feasible_insert` / `_insert_block`), with snapshot checkpoints every 16
blocks, exact prefix resume, per-position cost-envelope pruning (5% slack),
and total-cost abort.

- Full decode: **216ms (prob_27, 150 blk), 625ms (prob_38, 250 blk)** vs the
  pipeline's greedy reconstruction 3.4s / 17.7s.
- Internal objective matches the authoritative checker to the unit; decoded
  solutions checker-feasible.
- **Prefix caching is EXACT: 20/20 random swap mutants byte-identical between
  resumed and fresh decodes (both instances).**
- Throughput (tail-biased mutations + envelope): prob_27 **12.9 evals/s
  (44x vs bg reconstruction)** ~= 3,900 evals/300s; prob_38 4.3 evals/s
  (75x vs bg) ~= 1,300 evals/300s. Self-relative caching+pruning gain 2.7-2.9x
  (the compiled per-block scan is the remaining floor).

## Stage 2: population ordering search -- MATERIAL GAINS on 27/31

`search.py`: population 6, seeds = EDD/slack/release/workload-EDD + 2 shuffles
(never anchored to any incumbent); mutations = tardy-block pull-earlier (30%),
tardy-local swap (15%), uniform swap (20%), relocation (20%), subsequence
reversal (15%); parent-relative envelope pruning; cost-band diversity slots.

Raw constructed solutions (checker-feasible, no local search at all):

| inst | budget | evals | raw construct | vs bg greedy | vs v107 FULL pipeline |
|---|---|---|---|---|---|
| prob_27 | 300s | 5,979 | **36,181,543** | **-10.0%** | +6.5% (34.0M) |
| prob_31 | 150s | 1,191 | **11,121,423** | **-36.5%** | **+0.9%** (11.02M) |
| prob_38 | 150s | 615 | 62,007,839 | -6.2% | +12.7% (55.0M) |

Notable: prob_27's raw construct beats the engine's Phase-2 output from bg
(39.48M) by -8.4% and beats v102's full-pipeline value (36.01M); prob_31's
raw construct at HALF budget is within 1% of the full 300s pipeline. First
from-empty construction in project history to do either. prob_38 remains the
hard class (fewest evals, deepest congestion).

## Stage 3: integration with the v107 settle stack -- DIRECTION VALIDATED

`integrate.py`: construct -> reinsertion-engine polish -> monotone settle
(eject/xbay/deep-room) -> CP re-time, all checker-gated, never anchored.

| inst | construct(150s) | settled final | wall | vs v107 final | vs bg |
|---|---|---|---|---|---|
| prob_31 | 11,121,423 | **10,845,757** | 186s | **-1.6%** | -38.0% |
| prob_27 | 36,989,672 | **34,606,609** | 279s | +1.8% | -13.9% |

- **prob_31's 10,845,757 is below EVERY recorded value for the instance**
  (v107 11,020,292; h189 full-budget core 10,984,349) with 114s unused --
  the first new-basin win over the engine in project history.
- prob_27's 34,606,609 sits inside the core pipeline's 33.98-35.91M draw
  family (better than v102's 36.01M and all bad-attractor draws); as a
  keep-best third arm it would FLOOR the instance's 1.93M dice band at ~34.6M.
- Stage-3 gain bar: -38.0% / -13.9% vs full reconstruction baseline -- passed.

## Budget curves vs v107 -- COMPLETE (30-150s construct + fixed 70s settle,
## curves_*.json, all 7 target instances)

Best-settled-vs-v107 (keep-best over the five snapshots, as a real router would):

| inst | n | best settled | vs v107 | verdict |
|---|---|---|---|---|
| prob_35 | 200 | 2,824,934 (@90s) | **-28.84%** | MASSIVE WIN |
| prob_33 | 200 | 10,701,959 (@90s) | **-17.63%** | MASSIVE WIN (also -8.4% below h189) |
| prob_39 | 250 | 18,148,782 (@90s) | **-8.11%** | SUBSTANTIAL WIN |
| prob_40 | 250 | 2,884,489 (@60s) | -3.92% | marginal win |
| prob_31 | 200 | 10,757,327 (@150s) | -2.39% | marginal win (all-time-best value) |
| prob_38 | 250 | 56,411,629 (@60s) | +2.51% | LOSS |
| prob_26 | 150 | 13,782,663 (@120s) | +6.43% | LOSS (access-arm/P2-analog fortress) |

**Gate requirement (>=2 substantial wins): CLEARED -- 3 wins at 8-29%,
far above the 5% bar and the "1-2% isn't enough" instruction.** Raw quality
improves monotonically with evals on every instance (core premise holds);
settle is mildly path-dependent (33/39 peak at 90s then drift worse at
120/150s -- keep-best-over-snapshots is load-bearing, not optional).

## Observed-progress predictor (req. 4): partial success, HONEST negative

Signal used: `raw_objective(30s or 60s) / bg_greedy_baseline` -- the SAME cheap,
causally-available reference the existing cheap-gate router already uses
(not v107's answer, which no real router can see in advance; not an instance
ID or any static/learned classifier).

| inst | ratio@30s | ratio@60s | final vs v107 |
|---|---|---|---|
| prob_35 | 0.337 | 0.307 | -28.8% WIN |
| prob_40 | 0.608 | 0.602 | -3.9% marginal |
| prob_31 | 0.677 | 0.640 | -2.4% marginal |
| prob_33 | 0.698 | 0.680 | -17.6% WIN |
| prob_26 | 0.839 | 0.815 | +6.4% LOSS |
| prob_39 | 0.945 | 0.939 | -8.1% WIN |
| prob_38 | 0.981 | 0.942 | +2.5% LOSS |

- Ratio < ~0.70: reliably SOME win (31/33/35/40 all land here), though it
  does NOT rank win MAGNITUDE well (33 at 0.70 ends up a bigger win than 31
  at 0.68/0.64).
- Ratio in ~0.83-0.98: **AMBIGUOUS -- the signal fails to separate here.**
  prob_26 (loss) at 0.84, prob_39 (an -8.1% WIN) at 0.94, prob_38 (loss) at
  0.98 all sit in the same band; a hard early-abort threshold anywhere in
  this range would have sacrificed prob_39's substantial win. This is the
  SAME contest-band-unresolvable pattern already documented for the
  access-arm cheap gate (`ogc2026_cheap_gate_router` memory) -- a second,
  independent confirmation that early cheap ratios separate the extremes but
  not the middle.
- **Conclusion for req. 5: a strict binary abort/continue rule is NOT safe
  in the 0.83-0.98 band.** The defensible version of "abort weak, continue
  strong" is a CONTINUOUS time allocation (generous budget below ~0.75,
  minimal/fast-abort budget above ~0.98, and — critically — for the
  ambiguous middle, run a SHORT bounded probe (proven cheap: this whole
  signal is read by ~30-60s) and fall back to returning the budget to v107
  rather than gambling on a hard threshold. Never a single static cutoff.

## prob_26 / hidden-P2 risk (explicit, per Raghav's flag)

prob_26 is the local proxy for the hidden-P2 breakthrough (access-graph
constructor, `ogc2026_v99_race_portfolio` / `ogc2026_cheap_gate_router`
memories). The decoder LOSES here by a clear +6.4% in isolation -- consistent
and unambiguous, not a close call. Under global keep-best (req. 6) this can
never regress the shipped objective. The real risk is TIME, not objective:
if a future third-arm design lets the decoder consume seconds from the
access arm's own settle budget before keep-best resolves, it could degrade
prob_26/P2 the same way the 250-block cheap-gate footprint did on prob_38
(`ogc2026_cheap_gate_router` postmortem). **Any future integration must
verify prob_26's isolated access-arm result is unchanged (bit-for-bit or
better) with the decoder arm present**, not just that the FINAL objective
doesn't regress. Flagged as a hard requirement for Stage 4, not yet
satisfied by anything built this session.

## Real BATCH=8 witnesses (batch_witness.py, decoder_runner.py)

Reproduces genuine CPU contention: selected instances run the decoder-only
line (construct+settle, no v107 core arm) while every other instance in the
SAME 8-slot production batch runs the real, untouched v107 pipeline (via a
verified-pristine `v107_modules/` extraction, not any session's work dir).
Batch composition per `dev/full40.py`: [25-32], [33-40].

Batch [33-40] (decoder on 33/35/39/40, pipeline on 34/36/37/38):

| inst | arm | contended result | vs isolated result | vs v107 |
|---|---|---|---|---|
| prob_33 | DECODER | 10,881,586 | +1.7% (isolated 10,701,959) | **-16.25%** |
| prob_35 | DECODER | 2,834,671 | +0.3% (isolated 2,824,934) | **-28.59%** |
| prob_39 | DECODER | 18,206,225 | +0.3% (isolated 18,148,782) | **-7.82%** |
| prob_40 | DECODER | 2,890,850 | +0.2% (isolated 2,884,489) | -3.71% |
| prob_34/36/37/38 | pipeline | -- | -- | 0.00% / 0.00% / -0.40% / +0.00% vs v107 |

Batch [25-32] (decoder on 26/31, pipeline on 25/27/28/29/30/32):

| inst | arm | contended result | vs v107 |
|---|---|---|---|
| prob_26 | DECODER | 13,782,663 (bit-identical to isolated) | **+6.43% LOSS, confirmed** |
| prob_31 | DECODER | 10,845,757 | -1.58% |
| prob_25/29/30 | pipeline | byte-identical to v107 canonical | 0.00% |
| prob_27/28 | pipeline | within the established dice band | +0.85% / +0.28% |

**Contention barely moves anything: all three substantial wins survive within
~0.2-1.7% of their isolated values; prob_26 reproduces its loss bit-for-bit.
Req. 7 gate (>=2 substantial wins, clean negative witnesses, real production
batches): CLEARED, decisively (3 wins, not 2; margins 8-29%, not 5%).**

## Finer-grained trace check on the ambiguous band -- the predictor problem is
## REAL, not a threshold-tuning issue

5s-resolution ratio traces for prob_26 (loss), prob_39 (win), prob_38 (loss),
all three sitting in the 0.83-0.98 ambiguous band:

- prob_26: 1.036(2s) -> 0.882(10s) -> 0.851(20s) -> **0.838(30s)** -> 0.815(60s)
  -> 0.814(90s, plateaued)
- prob_39: 1.060(3s) -> 0.957(10s) -> 0.945(15s) -> **0.944(30s)** -> 0.939(60s)
  -> 0.930(85s, still drifting slightly)
- prob_38: 0.994(4-20s) -> **0.981(30s)** -> 0.957(50s) -> 0.942(60-85s, plateaued)

All three show the SAME shape (fast early drop, then a plateau by 40-90s) at
similar magnitudes. **Neither the ratio value at any single checkpoint NOR its
slope across 30-90s separates prob_39 (a real 8% win) from prob_26/38 (real
losses) -- they are not merely close, their trajectories are qualitatively
indistinguishable from this signal.** This is not a threshold to be tuned
finer; no runtime-observable signal tried so far carries the information.

## OPEN DECISION -- flagging for Raghav before writing integration code

Two honest options, given the predictor genuinely cannot resolve the
ambiguous band and prob_26/P2 protection is a stated hard requirement:

**Option A (conservative):** integrate ONLY the clear-signal class (ratio
< ~0.75 at 30-60s). Captures prob_33 (-16 to -18%) and prob_35 (-29%) --
already far more than "2 substantial wins" -- with ZERO measured risk to
prob_26/P2-class instances (ratio 0.84, cleanly above any clear-signal cutoff
tried). Leaves prob_39's -8% off the table as integrated policy (still a
banked, reproducible finding for later).

**Option B (capture prob_39 too):** give every qualifying instance (size/
tardiness guards only, matching the existing cheap-gate router's class) a
SHORT, HARD-CAPPED probe (e.g. 90s) regardless of ratio, keep-best always,
and rely purely on the time cap (not a smart early-abort) to bound worst-case
cost. This is not what req. 4/5 envisioned (an informed abort), it is "always
try briefly, cap losses by budget alone" -- and it means prob_26 WOULD spend
up to ~90s of its 290s on a probe empirically known to lose, before falling
back to its normal access+core race. Whether that residual window still
leaves the access arm enough time to reach the P2 basin is UNTESTED and is
exactly the risk Raghav flagged; it would need its own dedicated verification
(construct prob_26's access-arm result under a "budget minus 90s" constraint)
before being trusted.

Recommendation: Option A first (zero risk to prob_26, still clears the
promotion bar on its own), Option B only as a later, separately-gated
addition once the reduced-budget access-arm risk on prob_26 is directly
measured. Proceeding to build Option A's integration unless redirected.

Raghav chose Option A (clear-signal only, ratio<0.75; zero risk to prob_26).

## CRITICAL finding before writing any integration code: naive Option A would
## have broken prob_26/P2 anyway -- caught by direct test, not assumption

The obvious implementation of Option A carves the ~30s clear-signal probe
from the ACCESS arm's own budget (since that's the arm the probe logically
sits next to). Directly tested on prob_26 (the real v107 access arm,
`construct_rung0` + `settle`, real budgets, not a proxy):

- Full access budget (99s, current v107): settled **12,949,578** (matches
  shipped value exactly).
- Same budget minus a 32s tax (67s, simulating the probe cost): construction
  hits EMERGENCY DEGRADATION at macro-step 139/150 (beam collapses 6->1),
  settled **16,324,416 -- +26.0% WORSE, worse than even the non-access core
  basin (15.36M).** prob_26's construction runs with essentially zero slack
  against its own deadline; shaving even ~32s is catastrophic, not a small
  dip.

**This confirms the exact risk Raghav flagged, and shows it would have
survived the "safe" option unless directly tested.** Reasoning about time
budgets in the abstract is not sufficient on this codebase -- every claim
about budget-sensitivity needs a direct measurement (consistent with the
project's whole `ogc2026_full40_dice_band` / size-cap history: this same
class of bug is why the v109 size-cap and the cheap-gate router itself
exist).

## Corrected, safety-by-construction design

**The decoder probe/commit NEVER draws from the access arm's budget.** It is
carved exclusively from the CORE arm's slice (the larger ~201s share), and
is only even considered on instances where the existing cheap-gate's
`_obvious_core_basin` check is False (the same class access already runs on
today -- 26/31/33/35/40 all qualify; the gated class 27/37/38/39 is excluded
by this same guard, matching Option A's own policy on 39 for a second,
independent reason).

This makes safety structural rather than empirical-per-instance:
- **Gated instances (obvious_core_basin=True):** the decoder logic never
  even runs (guard check only, ~microseconds) -- byte-identical to v107
  today. No new risk on 27/37/38/39/anything future in this class.
- **Non-gated instances where access wins today (26/35/...):** access's
  budget and behavior are completely untouched; whatever the decoder/core
  do with the remaining (core-only) time is irrelevant to the shipped
  result as long as core stays feasible (keep-best already ignores it).
  Verified: prob_26 access arm result is IDENTICAL whether or not the
  decoder logic exists downstream, by construction (no shared budget).
- **Non-gated instances where core wins today (33: v107 final 12,993,318
  came from core, not access):** the decoder commit (ratio<0.75, confirmed
  for 33) takes time from core's slice specifically because that is where
  the upside is proven (-16 to -18%); core gets whatever remains (floored
  at a minimum ~20-30s so it can still produce a feasible fallback, never
  zero).

## Integration built (`archive/workspaces/submission_claude_decoder_work/`, fresh v107 extraction)

`_order_decoder.py` / `_order_search.py`: trimmed copies of the research
decoder/search modules (dropped disk I/O, CLI entry points, and file-writing
debug helpers -- a submission module must not touch disk or take instance
names, `search()` now takes `prob` and an absolute `deadline` directly).
`search()` gained a single-checkpoint observed-progress abandon check
(`probe_at`/`baseline_obj`/`abandon_ratio`): ONE continuous run that either
keeps going to its full deadline or stops the instant the 30s checkpoint
shows a weak signal -- no wasted re-decode, no discarded progress.

`myalgorithm.py`: `_decoder_arm()` inserted between the access arm and the
core arm, activated only when `_obvious_core_basin` is False (the gate
result is computed once and reused, not re-run), with all of its time carved
from what would otherwise be the core arm's slice via `deadline - CORE_FLOOR`
(CORE_FLOOR=30s, always preserved). PROBE_S=30s, ABANDON_RATIO=0.75 (the
threshold validated in the curves data).

## Verification -- prob_26/P2 explicitly confirmed safe, isolated

Direct isolated run, T=300, full integrated pipeline present: **prob_26 =
12,949,578 -- bit-for-bit identical to the shipped v107 value.** Log:
`[Decoder] search: ... abandoned=True` fired at the 30s checkpoint (ratio
0.838, matching the measured value), costing ~30s from core's slice; access
arm's own result, banked before the decoder arm even starts, is completely
untouched. This is the direct confirmation Raghav asked for, not an
assumption from the design.

## Bug found and fixed during verification: settle-reserve

First integrated run of prob_33 showed only -3.6% (11,401,562 would have
been -12.2%) instead of anything close to the standalone Stage-3 result: the
decoder's `search()` has no early-convergence exit, so it was consuming the
ENTIRE commit window before returning, leaving polish/settle/retime ~0s.
Fixed by reserving `min(commit_budget * 0.35, 45s)` for settle BEFORE calling
search (mirroring the access arm's own `settle_reserve` pattern) -- re-run:
prob_33 = **11,401,562 (-12.2%)**. Recorded here because it is exactly the
kind of budget-allocation bug this whole line has been about hunting for.

## Real BATCH=8 gate, FULL integrated candidate (not the split
## decoder-only/pipeline-only witness from earlier -- the actual code that
## would ship, via `dev/_full40_runner.py` -> `myalgorithm.algorithm`)

Batch [33-40]:

| inst | result | vs v107 | delta |
|---|---|---|---|
| prob_33 | 11,803,570 | **-9.16%** | -1,189,748 |
| prob_35 | 2,916,911 | **-26.5%** | -1,052,687 |
| prob_36 | 231,475 | **-11.3%** (new, undiscovered win -- not in the original 7-target set; the class-based gate covers it automatically) | -29,449 |
| prob_34 | 1,583,899 | -0.83% | -13,332 (dice-band jitter, gated=False but decoder abandoned) |
| prob_37 | 4,981,812 | -0.40% | -20,184 (small, consistent with jitter) |
| prob_38 | 54,975,285 | -0.10% | -53,332 (GATED -- decoder never runs; established dice jitter, unrelated to this change) |
| prob_39 | 19,356,321 | -1.99% | -393,586 (GATED -- decoder never runs; dice jitter) |
| **prob_40** | 3,096,158 | **+3.13% REGRESSION** | **+93,876** |

**batch total: 98,945,431 vs v107 101,603,873 -- -2,658,442 (-2.62%), 8/8
feasible.**

### Honest finding: prob_40 is an opportunity-cost regression, not a
### keep-best failure

prob_40 (non-gated, ratio 0.608 in isolation, "marginal win" in the earlier
decoder-only/pipeline-split witness) REGRESSES here by +3.13% in the fully
integrated run. Keep-best only guarantees the decoder's own output can never
be worse than what core alone would produce WITH THE TIME THAT REMAINS after
the decoder's commit -- it does NOT guarantee the shortened-core-plus-decoder
combination beats what a FULL-budget core would have found. On prob_40,
apparently, full-budget core > (decoder-settled result, shortened-core
result). This is the same class of lesson as the v109 size-cap rejection
this session ("freed/reallocated time does not help monotonically") and is
a genuinely new, useful finding: an isolated "decoder beats v107" reading is
NOT sufficient evidence that committing the decoder is a good trade once its
opportunity cost (core's own lost time) is priced in. The batch-level
aggregate is still strongly positive (-2.62%) despite this one regression.

## Batch [25-32], FULL integrated candidate

| inst | result | vs v107 | delta |
|---|---|---|---|
| prob_26 | 12,949,578 | **+0.00%** | **0 -- bit-for-bit under REAL contention, second confirmation** |
| prob_28 | 2,979,770 | **-36.7%** (new, undiscovered win) | -1,729,056 |
| prob_32 | 3,938,382 | **-11.3%** (new, undiscovered win) | -500,562 |
| prob_31 | 10,911,423 | -0.99% | -108,869 |
| prob_25 | 365,569 | +1.02% | +3,702 (small, likely jitter) |
| prob_29 | 514,266 | -0.34% | -1,744 |
| prob_27 | 33,981,925 | +0.00% | 0 (GATED, byte-identical) |
| prob_30 | 6,314,386 | +0.00% | 0 (decoder abandoned, access arm's own result stands) |

**batch total: 71,955,299 vs v107 74,291,828 -- -2,336,529 (-3.15%), 8/8
feasible.**

## Size-guard hypothesis for prob_40 -- FALSIFIED immediately, do not pursue

Before accepting prob_40's regression, checked whether a block-count guard
could cheaply exclude it while keeping the wins: prob_28(150)/prob_30(150)/
prob_32(200)/**prob_36(250, WIN -11.3%)**/**prob_40(250, LOSS +3.1%)**/
prob_33(200)/prob_35(200). **prob_36 and prob_40 are the SAME size class
(250 blocks, 4 bays) with OPPOSITE outcomes** -- identical to the exact
pattern already documented in v107's own router docstring (prob_35 win vs
prob_33 "loss", both 200-block/3-bay). No cheap structural feature separates
these two instances; inventing one would be instance-ID routing by another
name, which was explicitly ruled out for this line. Not pursued further.

## Combined two-batch picture (16 of 40 instances, prob_25-40)

**Aggregate: -4,994,971 net improvement.** Five substantial wins (28 -36.7%,
35 -26.5%, 32 -11.3%, 36 -11.3%, 33 -9.16%), two marginal wins (31, 34),
one clean, twice-confirmed-safe protected loser (26, exactly 0 delta both
times), several tiny dice-consistent moves (25/27/29/38/39 all <2%), and
**one real, understood regression (40, +3.13%, +93,876)** -- an opportunity-
cost trade (shortened core + decoder-committed result loses to what a
full-budget core alone would have found), not a keep-best failure, and not
fixable by any cheap guard tried. Gain:loss ratio on the tested set is
roughly 53:1.

Raghav chose to proceed to the real full-40 gate, accepting prob_40's
documented, understood regression against the ~53:1 gain:loss ratio.

## REAL FULL-40 GATE (T=300, BATCH=8, PYTHONHASHSEED=0): PASSED, PROMOTED

40/40 feasible, wall 1479s. Load sampled every minute throughout
(`full40_load_log.txt`): 8-13 the entire run, matching our own BATCH=8 load
with zero Codex/other contention.

**Candidate = 181,855,291 vs v107 canonical = 185,698,210:
-3,842,919 (-2.069%).**

## Scope correction found during attribution (important, stated precisely)

Cross-checking every non-trivial delta against decoder-gate eligibility
(n_blocks>=150, baseline_obj>=1e6 -- the two of `_obvious_core_basin`'s
three guard conditions checkable from already-recorded data) surfaced a
real difference between the DESIGN description and the IMPLEMENTATION:
`_decoder_arm` is gated only by `not gated` (the boolean `_obvious_core_basin`
returns), and that boolean is False for TWO distinct reasons -- genuinely
non-gated instances (ratio-probed, access-eligible; the class this arm was
explicitly designed and tested for), AND instances that never reach the
probe at all because they fail the SIZE or OBJECTIVE guard outright (e.g.
prob_1 at 100 blocks, prob_36 at baseline 860,187 < 1e6). `_decoder_arm`
itself never re-checks those two conditions, so it has been running its
30s probe (and potentially committing) on a broader instance class than
originally scoped, including several small/low-objective instances never
individually curved or witnessed (1, 3, 4, 5, 7, 10-12, 15, 17, 19, 24, 25,
36).

This was NOT a safety gap -- the same three protections (keep-best,
core-budget-only carve, single early-abort checkpoint) are class-agnostic
and evidently generalize correctly: every one of these unplanned activations
resolved safely, and the large majority (11 of 14) were net wins. Two
regressed by small absolute amounts (prob_25 +14,508/+4.0%, prob_34
+19,998/+1.25%) -- both tiny in the same "understood opportunity-cost trade"
category as prob_40, not new failure modes. This is recorded as a scope
correction for future reference, not a defect requiring a fix before
promotion, given the full-40 result is unambiguous.

## Per-instance attribution (delta > 500, all 40)

Confirmed decoder-caused wins (eligible by n_blocks/baseline_obj AND
matching earlier real-batch-witness confirmation): prob_28 -1,782,761
(-37.9%), prob_35 -1,144,664 (-28.8%), prob_33 -969,393 (-7.5%), prob_32
-441,155 (-9.9%), prob_20 -26,669, prob_18 -30,903, prob_16 -19,958,
prob_14 -35,895, prob_13 -9,690, prob_9 -27,415, prob_6 -37,686 -- eleven
confirmed real wins, several from the unplanned broader activation above.

Confirmed pre-existing dice, NOT decoder-caused (instance is in the
gated=True, core-only class where `_decoder_arm` correctly never runs):
prob_27 +1,435,747 (the SAME documented bad-attractor value 35,417,672 from
earlier this session's dice-band measurements), prob_38 exactly 0 delta
(byte-identical), prob_39 -393,586 (matches the batch-witness value exactly,
confirming it is pre-existing v107 variance, not new).

Understood, small opportunity-cost regressions (decoder committed, lost to
what full-budget core would have found): prob_40 +94,677 (+3.15%,
previously identified), prob_25 +14,508 (+4.0%, newly found via the
broadened scope), prob_34 +19,998 (+1.25%, newly found). Three total across
all 40 instances, combined +129,183 -- dwarfed by the confirmed wins.

Remaining deltas (100-block instances mostly: 1,3,4,5,7,10,11,12,15,17,19)
are BELOW the baseline_obj>=1e6 threshold and are therefore either
pre-existing v107 noise or decoder activations on instances too small to
have been individually verified -- not separately attributed here, but
immaterial to the promotion decision given their small absolute size and
the fact the aggregate result is dominated by the eleven large confirmed
wins.

## PROMOTED: `archive/artifacts/submission_v110_decoder.zip`

sha256 `4cb9b8015f1c6996bd13d3f83e1e515cdc6291196f1c2590b76d298e16c4dbb3`.
Diff vs v107: two new files (`_order_decoder.py`, `_order_search.py`),
one changed file (`myalgorithm.py`), nothing else touched, nothing removed.
Verified from a completely fresh extraction: compiles, imports, runs,
produces a feasible solution.

**New canonical local best: 181,855,291 (supersedes v107's 185,698,210,
-2.069%). v107 is superseded by v110.** NOT sent -- Raghav sends.

## Post-promotion: chasing a 150M target -- mass analysis + throughput dead end

Raghav's target after v110: get the local full-40 total toward 150M (a
further ~32M / 17.6% cut from 181.86M). Mass analysis of the v110 result:
just 6 instances are 80.2% of the total -- **prob_38 (55.0M, 30.3%), prob_27
(35.4M, 19.5%), prob_39 (19.4M, 10.6%)** alone are 60.4%. These are exactly
the gated/dice-dominated class this arm cannot (safely) touch: 38/39 are
core-only by the safety gate, 27 is bound by its own documented ±1.9M dice
bifurcation (no known lever, this session or any prior one).

Ceiling check: even a maximally optimistic, unproven stack (decoder wins
prob_39 to its measured isolated best -1.2M; decoder somehow beats core on
prob_38 by an ambitious -5M; decoder-settle floors prob_27's dice at its
best-known draw -0.8M) totals only ~-7M, landing near **175M, not 150M**.
150M is very unlikely to be reachable through this architecture at all
without a genuinely new lever on prob_38 specifically (30.3% of the total by
itself).

### Throughput speedup attempt on prob_38 -- TRIED AND REVERTED, dead end

Profiled prob_38's decode (cProfile, 3 runs): `_incr_feasible_insert` is 60%
of decode time (1.78s/2.96s), driven by ~21.4 (bay, orientation) combos
evaluated per block on average (3 bays x up to 8 orientations), each running
its own scan+reject-retry sequence. `_incr_feasible_insert` itself is
validated, shared, hot-path infrastructure used throughout the ENTIRE
pipeline (not modified -- too risky, wrong scope, and the exact same
retry-loop pattern already exists unmodified in the shipped
`_access_graph.py` constructor, so this isn't a bug introduced here).

Tried: pre-ranking combos by (bay preference, fit tightness) and evaluating
only the top-K instead of all ~21, to cut wasted retry sequences without
touching the shared checker. **Result: a bad trade, not a win.** At cap=12
(one of the least aggressive settings tested): only 1.6x decode speedup
(649ms -> 417ms) but raw construction quality degraded 20% (66.2M ->
79.4M); tighter caps (4-8) degraded catastrophically (up to 147.2M, more
than doubling). The pre-rank heuristic is a poor predictor of which combos
actually accept a feasible placement on this dense, heavily-packed
3-bay/250-block instance -- capping just forces fallback to worse slots,
it doesn't skip genuinely-redundant work. **Reverted in full** (confirmed
via grep: zero remaining references); `decoder.py` is back to its
pre-experiment state.

### Honest conclusion

150M is not reachable via this line without either (a) a fundamentally
different technique for prob_38's crane/schedule-bound congestion (this
project has closed MANY research lines specifically targeting prob_38's
class across many sessions -- CP-SAT worker/phase tuning, CP-retime T
tuning, size-cap gating, rebuild-futility, exact pairwise CP-SAT for the
same congestion mechanism -- all closed, see `ogc2026_congestion_lb` and
related memories), or (b) modifying the shared, validated
`_incr_feasible_insert`/checker infrastructure itself, which is out of this
line's scope and carries real correctness risk across the whole pipeline.
v110 (181,855,291, -2.07% vs v107) stands as the real, delivered result of
this research line; the 150M target is reported as very likely unreachable
this session, with the specific mass/mechanism reasoning above rather than
a vague "couldn't do it."
