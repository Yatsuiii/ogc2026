# Generalization check, corrected: fair same-size witnesses (100-block instances)

**Correction to the prior version of this report**: the original Stage-1 test
compared prob_22 (100 blocks) against prob_14 (250 blocks) and prob_29 (150
blocks), and concluded the frozen arm "only works on prob_22." That conflated two
different questions -- the original witnesses differed in SIZE, so the failure on
prob_14/prob_29 only demonstrates a scaling limit (the 40s construct budget
doesn't finish on 150-250 block instances), not that prob_22 is uniquely
favorable within its own size class. This report redoes the test with fair,
same-size (100-block) witnesses to separate the two effects.

Canonical baseline: `archive/artifacts/submission_v102_router.zip` (unchanged), full-40 =
187,178,918, 40/40 feasible. v102 reference values below are pulled from
`dev/full40_v102_router_300.json` (the canonical v102 full-40 record), not
re-run, to avoid any drift from the number this report compares against.

Frozen experimental arm (unchanged, not tuned): plain EDD, beam=60, original
`bay_sig` dedup, pure cost-sort, then v102 `_access_graph.settle`, run via
`research/pref_regret_beam/construct_and_settle.py`'s `run_combined()` with the
identical 40s construct / 300s total budget split used for the original prob_22
validation. Script: `research/generalization_check/run_100block_suite.py`.

## Stage 1 (corrected): every 100-block training instance

All nine instances confirmed at exactly 100 blocks before running anything
(`prob_1..4` from `dev/instances/`, `prob_21/22/23/24/25` from `dev/instances2/`).

| instance | n_bays | v102 objective | frozen-arm result | delta | runtime (construct/total) |
|---|---|---|---|---|---|
| prob_1 | 2 | 2,884 | 28,629 | **-892.68%** (catastrophic loss) | 38.5s / 38.6s |
| prob_2 | 3 | 3,690 | 17,140 | **-364.50%** (catastrophic loss) | 9.4s / 9.4s |
| prob_3 | 3 | 72,090 | 73,330 | -1.72% (minor loss) | 38.9s / 38.9s |
| prob_4 | 2 | 46,399 | 78,838 | **-69.91%** (severe loss) | 29.9s / 30.0s |
| prob_21 | 3 | 1,617,683 | **NO FEASIBLE SOLUTION** | total loss | 40.4s (timed out mid-construction) |
| prob_22 | 2 | 995,030 | **885,235** | **+11.03% (win)** | 38.9s / 40.3s (round-1 measurement) |
| prob_23 | 2 | 4,954,945 | **NO FEASIBLE SOLUTION** | total loss | 40.9s (timed out mid-construction) |
| prob_24 | 3 | 718,565 | **NO FEASIBLE SOLUTION** | total loss | 40.5s (timed out mid-construction) |
| prob_25 | 2 | 361,867 | 364,213 | -0.65% (minor loss) | 41.8s / 76.4s |

Z1/Z2/Z3 for every completed instance are in
`research/generalization_check/100block_suite_results.json` and the run log; all
completed feasible results pass the authoritative checker.

## What this corrects

The user's hypothesis -- that the original test used size-mismatched witnesses and
the real failure mode is a scaling limit, not a prob_22-specific artifact -- is
**partially right and partially not**:

- **The scaling limit is real and separate**: prob_21, prob_23, and prob_24 (all
  100 blocks, same size class as prob_22) STILL fail to complete construction
  within 40s (all three log timing out mid-construction, matching the same
  failure mode seen on prob_14/prob_29). So construction time is not purely a
  function of block count -- something about these three instances' geometry,
  weights, or bay layout makes the SAME 100-block beam search far slower
  per-step than prob_22's. Confining the claim to "100-block instances" would
  still be wrong, because 3 of 9 100-block instances fail outright too.
- **But controlling for size does NOT rescue the arm**: even restricted to
  same-size (100-block) witnesses, prob_22 is still the ONLY win (1/9). The other
  5 completed instances are all losses, three of them large (-893%, -365%, -70%).
  So this is not simply "prob_22 was an unfair small witness" -- it remains the
  outlier even among instances of its own size.

## Decision (per the task's explicit rule)

"If prob22 is the only meaningful win, do not integrate." "If at least 3/9
improve and their combined objective beats v102, identify the simplest free
structural feature separating wins from losses... only then build a narrowly
gated v102 branch."

**Result: 1/9 improve (prob_22 only).** This does not meet the >=3/9 threshold,
so no structural-feature analysis, no gate, no v102 fork, no batch-aware
validation, and no full-40 run follow. Per the rule's first branch, this
**confirms** (does not merely repeat) the prior conclusion: do not integrate.

## Explicit scope statement (as requested)

This arm is **not** "confined to 100-block instances" in a way that would make it
generally usable there -- it fails outright on 3 of 9 100-block instances and
loses (sometimes catastrophically) on 5 of the remaining 6. Its only validated win,
across every instance and every size tested to date (prob_1/2/3/4/14/21/22/23/24/
25/29 -- eleven instances across two size classes), remains **prob_22 alone**.
It should not be characterized as "scalable to 100-block instances," "narrow but
real for a size class," or any framing broader than: this specific arm, with this
specific frozen budget, wins on this one specific instance and has not been shown
to generalize to any other instance tried, of any size.

## Status: closed, no further action

Per the task's instructions, constructor tuning, larger-instance scaling work,
preference anchors, exchange experiments, and beam variants are not reopened by
this result -- this was purely a fairness check on the Stage-1 witness selection,
and the corrected, fairer test reaches the same practical conclusion as the
original one (do not integrate), while correcting the reasoning: the failure mode
on non-prob_22 instances is a MIX of a real construction-time scaling/variance
issue (present even within the 100-block class) AND prob_22 simply being an
outlier win, not a representative case of a broader class. No promotion, no gate,
no fork, no full-40.
