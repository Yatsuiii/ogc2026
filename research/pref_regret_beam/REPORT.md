# Preference-regret beam constructor: prob_22/29/14 diagnostic

**UPDATE (round 2, same day): the cheap two-stage approximate-regret frontier was
built and tested, and the kill rule triggered — see "Round 2" section at the bottom.
Scoring direction (regret-based next-block choice, in any form tried) is CLOSED for
this instance class. Plain EDD next-block choice + wide beam remains the best
config found (911,901 on prob_22, still short of the 20% promotion gate).**

Files created (all new, isolated from v102):
- `research/pref_regret_beam/pref_regret_beam.py` — from-empty constructor. Does not
  import, warm-start from, or call into `_access_graph.py` / `myalgorithm.py` /
  `_v95_core.algorithm`. Reuses only geometry/checker primitives (`Bay`, `Block`,
  `bg._find_earliest_slot`, `bg._block_bbox`, `M._gen_candidates`,
  `M._incr_feasible_insert`, `M._insert_block`, `M._build_operations`,
  `utils.check_feasibility`).

## Algorithm

Beam search over complete solutions, built block-by-block from empty:
- **Selection**: at each step, per beam state, pick the single highest-priority
  remaining block via `_choose_next`/`_priority`. Priority combines regret (best vs.
  2nd-best-bay marginal cost), preferred-bay scarcity, temporal slack, and geometry
  scarcity (`frontier_pool` bounds how many temporally-urgent candidates get the full
  evaluation, since it's O(bays x orientations x candidate positions) per block).
- **Placement**: `_block_options` enumerates every legal (bay, orientation, position)
  via the validated candidate generator + earliest-slot search, scored by real
  marginal weighted objective (not raw Z1).
- **Diversity**: children are deduped by `(bay_id, orient_idx)` per chosen block (not
  just bay, since with 2-4 bays that alone caps branching too hard), and states are
  deduped globally by their full bay-assignment signature.
- **Rollback**: `_resolve_stuck` undoes the last `rollback_window` insertions
  (bounded by `rollback_budget`) when a block has zero legal placements, then retries.
- **Scoring**: only COMPLETE states are scored, via `utils.check_feasibility` (the
  real weighted objective). Four deterministic order/weight variants are provided
  (`VARIANTS`); `run()` keeps the best fully-checked result across all of them.

## Results (raw constructor output, no polish/repair applied)

| instance | v102 (incumbent) | constructor best | delta | Z1 / Z2 / Z3 (v102) | Z1 / Z2 / Z3 (constructor) |
|---|---|---|---|---|---|
| prob_22 (primary) | 995,030 | **911,901** | **-8.3%** | 2 / 1188 / 2412 | 6 / 2101 / 2064 |
| prob_29 (witness) | 516,010 | 534,008 | +3.5% (regression, not catastrophic) | 1 / 5159 / 1624 | 2 / 6214 / 1629 |
| prob_14 (witness) | 117,604 | **104,488** | **-11.2%** | 0 / 432 / 868 | 0 / 655 / 761 |

Best prob_22 config: `beam_width=60, place_branch=8, frontier_pool=1 (strict EDD
block choice), weights=(reg=1.0, slack=300, scar=1.0, geo=1.0)`. Runtime ~38s.

## Runtime / beam statistics (prob_22)

- 100 blocks, 2 bays. One block placed per beam member per step (100 steps to
  completion).
- Beam-width scaling: 24 -> 955,088 (15s), 80 -> 920,584 (49s), 150 -> 911,901 (92s),
  200 -> 911,901 (126s). **Plateaus between beam 60 and 200** — wider beams stop
  finding anything new past ~60. This means the search saturates one basin quickly;
  it is not a matter of "give it more beam."
- The `(bay,orient)` dedup fix (initially deduped by bay only, which caps branching
  at n_bays=2 regardless of `place_branch`) let beam=60 match what beam=150 achieved
  before the fix — meaningful, but the plateau itself did not move.
- Real-regret variants (`frontier_pool` 6-12, evaluating multiple candidate blocks
  per step before choosing) were tested at matched WALL BUDGET (not matched beam):
  because full regret evaluation is 6-12x more expensive per step than strict EDD,
  the beam that fits in the same time is far narrower (4-8) and scores much worse
  (1.21M-1.49M) than the EDD/wide-beam config. This is a compute-allocation artifact,
  not evidence that regret-ordering is intrinsically worse — it was never tested at a
  beam width comparable to the EDD baseline.

## Promotion gate

- >=20% better than 995,030 on prob_22: **FAILED** (-8.3%, plateaued).
- Improvement on >=1 of prob_29/prob_14: **PASSED** (prob_14 -11.2%).
- No catastrophic regression/infeasibility on the other: **PASSED** (prob_29 +3.5%,
  feasible, not catastrophic).
- Overall: **GATE NOT CLEARED** (primary-target threshold is the binding constraint).

## Diagnosis

The failure is neither infeasibility nor candidate-coverage — it is a **beam
diversity ceiling**. All beam members converge onto minor variations of the same
attractor trajectory once beam width passes ~60; the (bay, orientation) branching
factor per block is too small (2-4 bays x a handful of orientations) to keep
discovering genuinely different partitions as the beam widens. Wider beam re-finds
the same local optimum instead of new ones.

Separately, the explicit regret/scarcity prioritization (the mechanism the task asked
for) has not yet had a fair test: it was only run at 6-12x higher per-step cost than
plain EDD, so at matched wall time its beam was too narrow to compete. It has not
been shown to help OR hurt on a level playing field.

## Next concrete change (not yet attempted)

Make `_priority`'s regret/scarcity evaluation cheap enough to run at EDD-comparable
beam width — e.g., approximate the "2nd-best bay" marginal cost from a per-bay
running estimate (load + nearest exit time) instead of a full
`_block_options` enumeration for every pool candidate — then re-run the frontier_pool
variants at beam=60-100 to get an apples-to-apples read on whether dynamic
regret-based ordering breaks the plateau that strict EDD hit. If it still plateaus at
the same ~912k, the ceiling is structural (branching factor, not ordering), and the
next lever would be deliberate diversity injection (forcing a subset of beam members
onto off-policy early bay choices) rather than more width or smarter ordering.

---

## Round 2: cheap two-stage approximate-regret frontier (same day)

New file: `research/pref_regret_beam/approx_regret_beam.py`. Implements exactly the
"next concrete change" above, plus diversity buckets:

- **Stage 1 (cheap, O(n_bays) per remaining block, all done with running state, no
  candidate geometry)**: `_approx_priority` ranks every remaining block using a
  `busy_until` envelope per bay (latest committed exit time, maintained
  incrementally on `BeamState` — new fields `busy_until`/`pref_deficit_sum` added to
  `pref_regret_beam.BeamState`, harmless to the existing exact paths) to approximate
  next entry/exit/tardiness without any position enumeration, plus static
  (occupancy-independent, precomputed once per instance) geometry scarcity, plus
  preferred-bay deficit and release/due slack.
- **Stage 2 (exact, shortlist only)**: the top `shortlist_k` (tested: 4) blocks by
  stage-1 priority get the real `_block_options` (full candidate geometry + slot
  search + incremental feasibility). The top 2 of those by EXACT regret are kept;
  each branches on its top 2 distinct (bay, orientation) placements — up to 4
  children per parent state, same place-branch semantics as before.
- **Diversity buckets**: `_select_beam` buckets children by a coarse
  (per-bay-load-bin, preference-deficit-bin) signature and caps survivors per bucket
  (`max_per_bucket=2`) before filling remaining beam slots by best cost, so one
  attractor trajectory cannot occupy the whole beam.

### Matched-wall-clock comparison, prob_22 (180s each; then a follow-up at matched
### effective beam width since the first approx run did not converge in 180s)

| variant | config | elapsed | effective beam | complete | best obj | Z1/Z2/Z3 |
|---|---|---|---|---|---|---|
| plain_edd | beam=60, frontier_pool=1 (EDD) | 36.7s | 60 | 60/60 | **911,901** | 6/2101/2064 |
| exact_regret | beam=8, frontier_pool=8 | 41.7s | 8 | 8/8 | 1,238,561 | 25/2012/2248 |
| approx_regret | beam=200, shortlist_k=4 | 181.9s (timeout) | 200 | **0/200** | — | no feasible complete state (didn't converge in budget) |
| approx_regret (re-run, matched effective beam) | beam=60, shortlist_k=4, buckets on | 135.6s | 60 | 60/60 | 1,779,233 | 40/1171/3106 |
| approx_regret (buckets disabled, pure cost-sort) | beam=60, shortlist_k=4, max_per_bucket=huge | 121.2s | 60 | 60/60 | 2,369,062 | 93/631/2818 |

### Expansions/sec, effective beam, diversity buckets (approx_regret, beam=60 w/ buckets)

- expansions/sec **degrades over the run**: 556 (step 20) -> 356 (step 40) -> 245
  (step 60) -> 196 (step 80) -> 166 (step 100), because the stage-1 cheap rank still
  runs over the *whole* remaining set every step (O(remaining x n_bays)), and that
  set only shrinks slowly while per-block stage-1 cost is roughly constant —  so
  stage 1 is not actually free at scale, it is O(beam x remaining x n_bays) per step.
- unique diversity buckets seen: 34 (buckets on) vs 13 (buckets off) — the bucket
  mechanism DOES increase state diversity as designed.
- but final objective is **worse with more diversity** (1.78M with 34 buckets vs
  2.37M with 13 mostly-degenerate buckets) — diversity alone did not fix it, it only
  made a bad trajectory less bad. Both are far worse than plain EDD's single,
  non-diverse, cost-sorted beam.

### Kill-rule verdict

**Kill rule triggered — closing this scoring direction.** At matched effective beam
width (60, the same as the winning plain-EDD config), the fair approximate-regret
frontier is **not 5% better than 911,901 — it is ~95% WORSE** (1,779,233). It does
not clear the bar even before asking whether it clears it by 5%; it does not beat
911,901 at all, with or without diversity buckets. Per the task's explicit
instruction ("continue to prob14/prob29 only if approximate regret beats 911,901 on
prob22"), **prob_29/prob_14 are not re-tested this round** — the gate is not met.

### Diagnosis (this is the useful negative result, not a dead end)

The isolation test (buckets on vs off, both beam=60) shows diversity buckets are not
the cause of the regression — they made a bad trajectory somewhat less bad (1.78M
vs 2.37M), not the reverse. The regression traces to the **block-selection rule
itself**: choosing the top-2-by-regret block from a cheap shortlist and forcing its
best placements produces a measurably worse construction order than simply always
placing the single most-urgent-by-due-date block next. This is now the second
independent test (round 1's expensive exact-regret at beam=8, and round 2's cheap
approximate-regret at matched beam=60) where regret-based next-block choice loses to
plain EDD on this instance. The compute-allocation excuse from round 1 is now ruled
out (effective beam width was equalized); the conclusion is that **regret-based
selection is directionally wrong for this instance class**, not merely
under-resourced. EDD's implicit heuristic — always clear the most temporally urgent
obligation first — appears to already be close to the right ordering discipline for
prob_22's structure, and the extra machinery (regret, scarcity, geometry scarcity,
diversity buckets) actively misdirects the search rather than refining it.

### Status (superseded by Round 3, see below): regret axis CLOSED. Plain EDD + wide
beam (60-90) remained the best config, -8.3% on prob_22, short of the 20% gate.

---

## Round 3: spatially diverse top-k placement branching (same day, 2026-07-18)

Task: keep EDD ordering exactly fixed (established as the right heuristic by rounds
1-2) and branch on multiple topologically distinct placements per (bay,
orientation) group instead of one, on the hypothesis that the round-1 plateau came
from too few distinct spatial realizations per block, not from ordering.

New file: `research/pref_regret_beam/spatial_beam.py`. Reuses `BeamState`/`_apply`/
`_resolve_stuck`/`score_complete` from `pref_regret_beam.py`; adds a `spatial_sig`
field to `BeamState` (harmless to the EDD/regret paths, which never read it).
`_enumerate_by_group` is the same geometry/slot-search/feasibility pipeline as
`_block_options`, kept grouped by `(bay, orientation)` instead of flattened.
`_select_alternatives` picks up to `spatial_k` alternatives per group by TOPOLOGY,
not tied-score rank: `best` (lowest marginal cost — guarantees the pre-existing
single-best branch always survives), `entry` (earliest feasible entry at a
materially different coarse grid position), `clear` (max clearance from bay walls /
other placed blocks among what's left, a proxy for leaving room for future tight
blocks). Groups are capped to the cheapest `max_groups=8` per state (matching the
911,901 reference's `place_branch=8`) so `spatial_k` only adds alternatives WITHIN a
fixed per-state budget, not a bigger one. State-level dedup uses `spatial_sig`
(bay + coarse x/y bucket per placement) instead of `bay_sig` (bay only).

### An important discovery made while validating the reference

Before trusting any spatial_k result, I verified `spatial_k=1` (single-best per
group) reproduces the 911,901 reference exactly. **It does not** — it produced
1,217,046, ~33% worse. Isolating the cause (`_expand_state` vs `_expand_state_spatial`
side-by-side on the same empty state) found that **round 1's `_expand_state` already
generated up to 8 distinct (bay, orientation) children per step (the round-1
`(bay,orient)` dedup fix was working as designed), but the per-STEP state-level dedup
(`seen_sigs` keyed on `bay_sig = (block_id, bay_id)` pairs, no orientation/position)
silently collapsed almost all of them back down to 1 survivor per parent**, because
every orientation variant of the same block in the same bay produces an IDENTICAL
`bay_sig`. Concretely: for the very first block placed, `_block_options` returns 8
tied-cost items in bay 0 (one per orientation) and 8 in bay 1; `_expand_state`
correctly builds 8 distinct-key children, but `_expand_state` calling code's
`seen_sigs`/`bay_sig` check then discards 7 of them, leaving 1. **This means round
1's reported "wide beam" was never actually exploring many distinct spatial
realizations per parent — its real diversity mechanism was purely across DIFFERENT
PARENT STATES' bay-assignment choices (2 bays -> at most 2 genuinely different
branches per block), and the round-1 plateau (beam 60-200 all converging to
~911,901-920,584) is explained by that: there just aren't many genuinely different
bay-assignment vectors the greedy cost function finds attractive, so most of a wide
beam's members are near-duplicates by bay_sig once construction is far enough
along.** This is a more precise mechanism than round 1's "branching-factor ceiling"
framing — the ceiling is specifically the state-dedup granularity, not the candidate
generation.

### Matched-cost comparison, prob_22 (100s budget each, beam=60, max_groups=8)

| variant | avg alternatives/group | best obj | vs 911,901 reference |
|---|---|---|---|
| reference (pref_regret_beam.construct, bay_sig dedup) | 1 (but collapsed further by bay_sig) | **911,901** | baseline |
| spatial_k=1 (spatial_sig dedup, single-best/group) | 1.00 | 1,217,046 | +33.5% (worse) |
| spatial_k=2 (best + entry) | 1.99 | 1,116,256 | +22.4% (worse) |
| spatial_k=3 (best + entry + clear) | 2.95 | 1,116,256 | +22.4% (worse, `clear` alternative won 0 additional complete states over k=2) |

Beam survival by alternative type (100 steps, beam=60): k=1 all 5,948 survivors were
`best`; k=2 had 4,062 `best` / 1,886 `entry`; k=3 had 3,573 `best` / 1,506 `entry` /
869 `clear` (the `clear` alternative does survive into the beam sometimes, it just
never produced a better FINAL complete state than what `entry` already found).
Expansions/sec degrades similarly across all three (448->163 exp/s over the run) as
more of each state's beam is spent on already-placed-heavy bays. Unique spatial
signatures per depth run in the hundreds-to-low-thousands and don't collapse the way
`bay_sig` does — confirming `spatial_sig` genuinely preserves per-placement
diversity that `bay_sig` was silently destroying.

### Promotion rule verdict

**FAILS — closing this axis.** None of the three spatial variants beats 911,901 at
all, let alone by the required 5%; spatial_k=2/3 (1,116,256) IS meaningfully better
than spatial_k=1 (1,217,046, confirming spatial diversity helps RELATIVE TO ITSELF),
but every spatial variant is 22-34% WORSE than the coarser bay_sig-deduped
reference. Per the task's rule, prob_14/prob_29 are not tested, and no
integration/full-40/C-port/new ordering heuristic follows.

### Diagnosis: why spending the same cost budget on spatial diversity backfires

At fixed beam width (60), spending the per-step child budget on more alternatives
per group leaves less room, comparatively, for many distinct PARENT trajectories
to survive — the surviving beam ends up richer in near-duplicate offspring of
whichever few parents currently look cheapest (same parent, different corner of the
same bay), and poorer in the across-parent bay-assignment diversity that the
911,901 reference's coarse dedup was — inadvertently — preserving instead. In other
words: round 1's "accidental" collapse of spatial diversity via `bay_sig` was not a
bug that suppressed a better result; it was, empirically, PROTECTING the beam's
diversity budget for the dimension that actually matters for this instance
(which bay each block lands in), by refusing to let one parent's many
near-identical spatial children crowd out other parents. Making spatial diversity
explicit and preserving it (`spatial_sig`) does not help because the extra
granularity it protects is the wrong axis to protect.

### Status (superseded by Round 4, see below): three axes ruled out (exact-regret,
approximate-regret, spatial diversity). Plain EDD + `bay_sig` dedup remained best,
-8.3% on prob_22.

---

## Round 4: parent-balanced bay-assignment beam selection (same day, 2026-07-18)

Round 3 concluded that `bay_sig` dedup's ACCIDENTAL protection of across-parent
bay-choice diversity is the only mechanism that has ever produced a gain here, and
that every attempt to add per-block diversity instead spends the fixed beam budget
on near-duplicate children of a few cheap parents, crowding that mechanism out.
This round tests that conclusion directly: change ONLY the beam's survivor
selection (which children survive each step), leaving EDD ordering,
per-parent candidate generation (single-best per (bay,orientation), capped at
`place_branch=8`, exactly `_expand_state`'s logic), the `bay_sig` dedup, and
`beam_width=60` completely untouched.

New file: `research/pref_regret_beam/parent_balanced_beam.py`. Every child is
tagged with `(parent_index, chosen_bay)`. Three survivor-selection modes, all
sharing a base "keep the globally cheapest child as an anchor, then one best child
per distinct parent, then fill remaining slots capped at 2 survivors/parent" scheme:
  - **balance**: exactly that base scheme.
  - **coverage**: adds a forced coverage pass before the per-parent fill, pulling in
    the cheapest not-yet-survived candidate for any bay that has fewer than
    `15% * beam_width` survivors, so one bay's transient cost advantage can't shut
    the other bay out entirely.
  - **load_pref**: same base scheme, but the per-parent fill order is round-robined
    across coarse (per-bay cumulative load, cumulative preference-deficit) buckets
    (using the `pref_deficit_sum`/`loads` fields already tracked on `BeamState`)
    instead of pure cost order, so parents on genuinely different load/preference
    trajectories get priority over near-duplicates of the cheapest parent.

### Matched-cost comparison, prob_22 (100s budget, beam=60, place_branch=8)

| variant | best obj | vs 911,901 reference | parent survival (start/mid/end/avg) | bay entropy (start/mid/end) |
|---|---|---|---|---|
| reference (`construct`, pure cost-sort) | **911,901** | baseline | n/a (not tracked in the original driver) | n/a |
| balance | 1,142,851 | +25.3% (worse) | 1 / 60 / 60 / 53.1 | 0.00 / 0.00 / 0.00 |
| coverage | 1,009,153 | +10.7% (worse, best of the three) | 1 / 60 / 60 / 49.6 | 0.00 / 0.00 / 0.12 |
| load_pref | 1,142,851 | +25.3% (worse, identical to balance) | 1 / 60 / 60 / 53.1 | 0.00 / 0.00 / 0.00 |

Unique `bay_sig` count among survivors is always == beam size at mid/end (60/60) in
every mode, confirming `bay_sig` dedup remains fully in effect as required (it was
never disabled, only the ranking of who survives changed). Z1/Z2/Z3: balance
21/2286/2140, coverage 11/1630/2144, load_pref 21/2286/2140 (reference: 6/2101/2064
— note the reference's Z1 is already the lowest of all four, another sign the pure
cost-sort was already doing something the balanced variants disrupt).

### The critical, unexpected instrumentation result: bay entropy stays ~0

Despite `parent_survival` climbing to 58-60 (near-maximal — almost every distinct
parent from the previous step IS represented in the next beam), **bay-choice
entropy among survivors stays at 0.00 for nearly the entire run** under both
`balance` and `load_pref` — i.e., at any given step, essentially ALL ~60 surviving
parents, however different their earlier histories, agree on the SAME bay for the
CURRENT block. `coverage`'s forced pass only nudges this to 0.12 by the end (still
far from balanced) and is the only variant that meaningfully improves over the
other two (1,009,153 vs 1,142,851), consistent with entropy being the lever that
matters, but 15%-target coverage is nowhere near enough to recover, let alone beat,
the reference.

**This falsifies round 3's framing, precisely.** Parent diversity (many distinct
parent states surviving) and bay-choice diversity (which bay this step's block
goes to) are NOT the same thing, and are not even correlated here: you can have
maximal distinct-parent survival (53-60 out of 60) while every one of those parents
picks the identical bay for the current block, because the greedy marginal-cost
formula's bay preference for a given block is overwhelmingly path-INDEPENDENT this
early/mid in construction — different parents' different PAST bay choices barely
change which bay looks cheapest for the NEXT block. Reference's own bay_sig-based
"accidental" mechanism must therefore be doing something more specific: it doesn't
create bay-choice diversity going forward so much as it preserves a small number of
genuinely different FULL trajectories (each internally consistent) without ever
letting the explicit selection machinery second-guess which one item, of a nearly
cost-tied set, gets to survive — any active REBALANCING of survivors (by parent OR
by bay) perturbs cost-based selection away from whichever few trajectories the
pure-greedy walk was already coherently building, and every one of those
perturbations tested (rounds 2, 3, and now 4) has made things worse, never better.

### Promotion gate verdict

**FAILS — closing this axis, and closing the constructor's diversity-engineering
line of research entirely.** No variant beats 911,901 at all (best is coverage at
+10.7% WORSE), let alone by the required 5%. Per the task's rule, prob_14/prob_29
are not tested, and no integration/full-40/C-port/new ordering heuristic/extra gate
follows.

### Status: CLOSED. Four independent rounds (exact-regret selection,
approximate-regret selection, spatial placement diversity, parent/bay-balanced
survivor selection) have now all tried to explicitly re-engineer some form of beam
diversity on top of plain EDD, and every one of them made prob_22 worse than the
plain, undisturbed, pure-cost-sort walk. The reference's 911,901 (-8.3% vs v102,
short of the 20% promotion gate) was this constructor's ceiling on prob_22 without
a genuinely different mechanism -- which round 5 (below) supplies and tests.

---

## Round 5: composition with the proven v102 settlement engine (same day, 2026-07-18)

Corrected framing motivating this round: 911,901 raw (Z1=6, Z2=2101, Z3=2064) is
numerically already better than v102's 995,030 (Z1=2, Z2=1188, Z3=2412) -- the
constructor reached a genuinely different, MORE preference-satisfying basin
(lower Z3) at the cost of some unfinished tardiness and load balance (higher
Z1/Z2). This is exactly the shape of state that `_access_graph.py`'s
`settle`/`_settle_full` (v102's proven monotone settlement passes: ejection chains
to stall, cross-bay relocate, deep-room) was built to finish, as it did for an
independently-constructed basin in the P2 breakthrough. This round does NOT modify
the constructor (frozen exactly as in round 1: `beam_width=60, place_branch=8,
frontier_pool=1`, pure cost-sort, `bay_sig` dedup -- rounds 2-4 stay closed) or the
settlement engine; it only composes them.

New file: `research/pref_regret_beam/construct_and_settle.py`.

**Verification (step 4, executed via `--verify`)**: read `settle()`'s and
`_settle_full()`'s source directly. `settle(prob, sol, deadline)` calls
`_reset_order_state()` + `M._order_keys.update(_solution_order_keys(sol))` then
`_settle_full(prob, sol, deadline)`, which does
`assignments, placed, schedules, loads = M._parse_solution(prob, sol)` -- parsing
ONLY the supplied `sol`. Neither function references `baseline_greedy` (v102's
Phase-1 constructor) or any other incumbent source. **Confirmed: settlement starts
only from the supplied solution and does not inject or rebuild the v102 Phase-1
incumbent.**

**Steps 1-2 (freeze + save/replay)**: the frozen config was rebuilt and reconfirmed
911,901 (Z1=6/Z2=2101/Z3=2064) a 4th independent time. Saved to
`prob22_raw_911901.json` and replayed through the authoritative checker.
**Bug caught and fixed during this step**: the first save attempt used
`json.dump(..., sort_keys=True)`, which alphabetically re-sorts the `operations`
dict's STRING time-keys ("10" < "3" lexicographically) -- this scrambles the
chronological insertion order that `check_feasibility`'s Stage-1 parser silently
depends on (it processes `operations.items()` in iteration order and drops an EXIT
seen before its ENTRY), corrupting the replay into a false Stage-1 infeasibility
with matching objective `None`. Not a bug in the constructor or the checker --
purely an artifact of this round's own save routine, fixed by dropping
`sort_keys=True` (`_build_operations` already inserts in numeric time order, which
must be preserved). Replay confirmed correct (911,901) after the fix.

### Settlement-only diagnostic (from the saved raw solution, budgets 30/60/120/240s)

| budget | objective | Z1 | Z2 | Z3 | phases that produced a gain |
|---|---|---|---|---|---|
| 30s | 885,235 | 4 | 2101 | 2064 | eject |
| 60s | 885,235 | 4 | 2101 | 2064 | eject |
| 120s | 885,235 | 4 | 2101 | 2064 | eject |
| 240s | 885,235 | 4 | 2101 | 2064 | eject |

Settlement converges in **~0.3 seconds at every budget tested, then stalls
completely** -- one ejection-chain round finds a single improving move (Z1 6->4,
i.e. clears some but not all of the unfinished tardiness) and nothing else ever
fires again, at 30s or at 240s. `xbay_relocate` and `deep_room` never produce a
gain on this incumbent at any budget (Z2 and Z3 are completely untouched --
2101/2064 unchanged from the raw solution in every row). More settlement time buys
nothing: this is a hard local-search stall, not a budget-starvation issue.

### Combined run (40s construct + settle to a 300s hard total)

Total elapsed 40.3s (settlement finished near-instantly, well under budget).

| stage | objective | Z1 | Z2 | Z3 |
|---|---|---|---|---|
| raw (construct only) | 911,901 | 6 | 2101 | 2064 |
| settled | **885,235** | 4 | 2101 | 2064 |
| final (keep-best) | 885,235 | 4 | 2101 | 2064 |

Improvement raw -> settled: **-2.92%**. Matches the diagnostic exactly (as
expected, since settlement is deterministic and budget-insensitive here).

### Promotion gate verdict

**FAILS on both conditions.**
- Must beat 911,901 by >=5% (target <=866,306): actual improvement is only
  **2.92%** (885,235) -- short.
- Must finish below 796,024 (the original 20%-vs-v102 gate): 885,235 is **far
  above** 796,024 -- short by a wide margin.

Settlement did not regress toward v102's 995,030 (it stayed on the constructor's
own, better, basin and even improved it slightly) but it also could not close
anywhere near the required gap -- it stalls at a small partial tardiness fix and
never touches the load-balance or preference terms at all. Per the task's rule,
**prob_14/prob_29 are not tested**, and no integration/full-40/C-port/new
ordering heuristic/extra gate follows. The beam-selection axis (rounds 1-4) is not
reopened by this result.

### Status: CLOSED. This was the intended, correctly-framed final test of the
constructor -- an independent from-empty basin handed to the proven settlement
engine, exactly as the P2 breakthrough's access-graph composition worked. It did
not work here: the raw basin's unfinished tardiness (Z1=6) is not the kind of
local, easily-repositionable slack that ejection chains / cross-bay relocate /
deep-room are built to clear (consistent with the project's separately-established
finding that tardiness on these instances is largely CRANE-bound, not a
local-repair-recoverable slack -- see
`ogc2026_bbox_placement_gap.md`/`ogc2026_geometry_bound_ceiling.md` in memory).
The entire pref_regret_beam constructor research line (five rounds: exact-regret,
approximate-regret, spatial diversity, parent/bay-balanced selection, and
construct+settle composition) had reached this point closed on prob_22, with
round-1's raw 911,901 (-8.3% vs v102) as the best result. Round 6 (below) tests one
more, more targeted mechanism before final closure.

---

## Round 6: preference-anchor constructor portfolio (same day, 2026-07-18)

Motivation: round 5's settled 885,235 decomposes as tardiness 13,333*4=53,332,
workload 3*2101=6,303, preference 400*2064=825,600 -- preference dominates almost
completely. Rounds 2-4's generic beam-diversity mechanisms failed because they
perturb the WHOLE trajectory to chase a diffuse signal; this round targets the
concentrated signal directly by forcing ONE (then pairs of) specific
preference-deficit block(s) into their highest-preference bay during an otherwise
completely unmodified from-empty reconstruction, then settling.

New file: `research/pref_regret_beam/anchor_portfolio.py`. Does NOT modify the
frozen constructor or the settlement engine. `construct_anchored(..., anchors={})`
reproduces the frozen 911,901 EXACTLY (verified before running any anchor trial),
confirming the wrapper changes nothing except the one filter: when the block whose
turn it is (chosen by the completely unmodified strict-EDD `_choose_next`) is a
designated anchor, its candidate options are filtered to only its forced bay before
the existing (bay, orientation) distinct-branch capping and `_resolve_stuck`
rollback -- position, orientation, and timing stay fully open, every other block
follows identical unmodified logic, exactly as specified (a full from-empty
reconstruction around one preference commitment, not incumbent relocation).

**Anchor ranking (diagnostic-only; the rule -- preference deficit -- is the
generalizable part, block IDs are only this run's output)**: from the settled
885,235 solution, 29 blocks have positive `max(bay_preferences) -
preference[current_bay]`, summing to exactly 2064 (`* w3=400` = 825,600, matching
the decomposition above bit for bit). Top 12: ten blocks at deficit=100, two at 98
(blocks 5,14,15,24,28,33,55,61,67,88,78,98), all currently in bay 1 with preferred
bay 0 -- so all 12 anchor trials forced their block into bay 0.

### Residual Z3 contribution distribution

Top-12 candidates alone account for 10*100+2*98=1,196 of the 2,064 total deficit
(*400 = 478,400 of 825,600, ~58%). The remaining 17 lower-deficit blocks account for
the other 868 (*400 = 347,200, ~42%) -- so even a hypothetically perfect fix of all
12 anchors individually could not fully close Z3; the signal is concentrated but not
total.

### Single-anchor results (construct_budget=60s, settle_budget=60s each)

| block | forced bay | final obj | vs 885,235 | Z1 | Z2 | Z3 | entry/exit | moved blocks |
|---|---|---|---|---|---|---|---|---|
| 5 | 0 | 885,235 | +0.00% | 4 | 2101 | 2064 | 46/57 | 0 |
| 14 | 0 | 933,793 | -5.49% (worse) | 6 | 1665 | 2122 | 40/52 | 4 |
| 15 | 0 | **NO FEASIBLE SOLUTION** (construct+rollback could not place it) | | | | | | |
| 24 | 0 | 973,829 | -10.01% (worse) | 7 | 2566 | 2182 | 33/48 | 10 |
| 28 | 0 | **876,392** | **+1.00%** | 3 | 2531 | 2072 | 40/49 | 6 |
| 33 | 0 | **876,392** | **+1.00%** (tied with 28) | 3 | 2531 | 2072 | 49/61 | 6 |
| 55 | 0 | 880,788 | +0.50% | 2 | 1774 | 2122 | 6/14 | 6 |
| 61 | 0 | 1,012,713 | -14.40% (worse) | 6 | 1305 | 2322 | 14/30 | 9 |
| 67 | 0 | 964,671 | -8.97% (worse) | 1 | 2446 | 2360 | 33/47 | 6 |
| 88 | 0 | 885,274 | -0.00% (flat) | 4 | 2114 | 2064 | 39/53 | 2 |
| 78 | 0 | 921,707 | -4.12% (worse) | 2 | 1547 | 2226 | 25/36 | 11 |
| 98 | 0 | 919,688 | -3.89% (worse) | 4 | 1852 | 2152 | 36/47 | 5 |

**8 of 12 anchors made the settled result WORSE** (some substantially: block 61
-14.4%, block 24 -10.0%, block 67 -9.0%), one was flat (block 5), one negligibly
worse (block 88), and only two tied for the best result at a modest **+1.00%**
(blocks 28 and 33, both 876,392 -- note their Z2/Z3 are identical, 2531/2072,
suggesting the same downstream reconstruction basin). One anchor (block 15) could
not even find a feasible complete solution within the frozen rollback budget --
forcing it into bay 0 this early in the EDD sequence apparently creates a
geometric/temporal conflict the existing `_resolve_stuck` (bounded rollback) cannot
recover from. Every anchor caused OTHER blocks to change bay too (`moved_blocks`
2-11), confirming these are genuinely different global reconstructions, not local
tweaks -- and mostly not for the better: forcing one high-deficit block into the
shared preferred bay evidently crowds bay 0 in a way that pushes some OTHER
high-deficit blocks further from their own preference (several results show Z3
*increasing* past the 2064 baseline, e.g. block 61 -> 2322, block 67 -> 2360).

### Escalation

Best single anchor improvement is **1.00%** (blocks 28/33), below the 2% threshold
the task sets for escalating to pair trials. **Pair escalation correctly skipped**
per the task's rule -- no pair trials were run.

### Promotion gate verdict

**FAILS.** Overall best = 876,392 (+1.00% vs 885,235) -- far short of the required
5% (target <=840,973) and far short of the 796,024 target. Per the task's rule ("if
no single or pair anchor improves by 5%, close this mechanism"), **prob_14/prob_29
are not tested**, and no full-40/integration/C-port/added randomness/regret/spatial
diversity follows.

### Diagnosis

The missing ~89k-98k is NOT concentrated in one or two greedy bay choices the way
the task's hypothesis suggested -- forcing any single one of the ten equally
highest-deficit blocks into its preferred bay barely moves the needle (+/-1%) or
actively backfires (down to -14%), because all 12 candidates compete for the SAME
scarce preferred bay (bay 0) under the SAME instance geometry/timing constraints;
committing one early doesn't free capacity for the others, it consumes it. The
preference cost is real and concentrated in WHICH blocks have deficit (29 of ~100),
but not concentrated in a small number of INDEPENDENTLY fixable DECISIONS -- fixing
one anchor's bay does not help, and often hurts, the collective preference outcome
across the rest, because they are all drawing on the same limited bay-0 capacity
under the same schedule.

### Status: CLOSED. This concludes the pref_regret_beam constructor research line
on prob_22 across six rounds (exact-regret, approximate-regret, spatial diversity,
parent/bay-balanced selection, construct+settle composition, and preference-anchor
portfolio). **The best result across all six rounds remains the round-1 raw
911,901 (-8.3% vs v102), short of the 20% promotion gate.** No mechanism tried --
selection-policy tweak, composition with the proven settlement engine, or targeted
single/pair preference-anchor commitment -- got closer to the gate without either
regressing something else or (in round 6's case) simply not moving the needle
enough. Further work on this constructor for prob_22 needs evidence for a
different mechanism class than anything tried in rounds 1-6.
