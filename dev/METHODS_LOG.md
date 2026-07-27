# OGC 2026 — Methods Log (every lever tried, with verdicts)

Consolidated record so the experimental history survives context compaction. Scoring is
RANK-based per problem (R − n_b, ties share max); the winnable ranks are the tardiness-bound
P3–P6; P1/P2 (Z2/Z3) are near-ties for all strong teams. v8 = our proven floor (was tier 3,
now **tier 5** as the field improved). Grading server has gurobipy/ortools/scipy/shapely/numpy.
Hard constraints: never auto-send; utils.py & baseline_greedy.py ship UNMODIFIED (we monkeypatch
from myalgorithm instead); 12h submission cooldown.

## 2026-07-07 — validation rule update: full-40 required for solver conclusions

Recent R2.2/R2.3 work repeatedly produced contradictory conclusions from small instance subsets
(`prob31/38/40` or similar). Small subsets are now smoke tests only. They may be used for:

- syntax/import checks;
- crash detection;
- feature-off identity checks; and
- measuring whether a mechanism triggers at all.

They may **not** decide production integration.

**Rule going forward**

Every solver conclusion must be checked on all 40 training instances. For ship decisions, use the
competition-shaped 300-second full-40 unless time makes that impossible. If a shorter full-40 screen
is used, label it as a screen, not a final gate.

This is mandatory for v42/v43 work because board evidence is cell-specific: v42 improved P4/P6
while regressing P3/P5. Three local instances cannot reliably predict that pattern.

## 2026-07-06 — R1.1b Xpress preference-sign model validation

**Hypothesis**

Within the validated Xpress Phase-1.5 port, changing only the preference coefficient from the
current raw chosen score to the official `max(preference) - chosen_preference` penalty produces
the intended mathematical model and a materially different bay assignment.

**Implementation**

Extended `dev/xpress_phase15.py` with a `preference_mode` argument. The only mathematical
difference between `raw` and `official` is the coefficient on each assignment variable. Backend,
constraints, overlap pairs, time limit, MIP gap, thread count, and lack of fit constraints are
unchanged. Added `dev/xpress_sign_check.py`; no submission source changed.

**Validation**

- Exhaustively enumerated prob_1 (7 blocks), prob_5 (6), and prob_21 (6) for both coefficient
  modes.
- In all six checks, Xpress matched the enumerated global optimum, independently recomputed
  objective, and an exact optimal assignment.
- Repeated the full prob_21 official-mode solve: assignment and objective were identical.
- Ten-second full solves changed 47/100 assignments on prob_1, 66/100 on prob_21, and 194/250
  on prob_38.

Raw artifact: `dev/results/r11_xpress_sign_check.json`.

**Conservative interpretation**

The mathematical intervention is implemented correctly and is not inert. These time-limited
full MIPs have large optimality gaps, however, and their conflict/load/preference tradeoffs are
not monotone in the official preference component on every instance. This validates the model
change, not a competition-solver improvement. Feasible hint realization and downstream engine
quality remain untested.

**Kill gate**

Passed: all tiny exact checks, independent recomputations, repeat determinism, and material-change
checks succeeded.

**Verdict**

**PASS at the model level; proceed to fixed-state downstream validation.**

### R1.1b downstream realization result

Added `dev/xpress_sign_realization.py` to hold the baseline, warm start, MIP settings, solve
time, hint-application time, and production realization path fixed while changing only the
preference coefficient. No engine or restart work ran.

| instance | baseline obj | raw requested / reported target moves | raw full check | official requested / reported target moves | official full check |
|---|---:|---:|---|---:|---|
| prob_1 | 271,451 | 46 / 46 | infeasible, Stage 2 (1 violation) | 0 / 0 | feasible, unchanged |
| prob_21 | 2,011,853 | 69 / 67 | infeasible, Stage 2 (74 violations) | 58 / 58 | infeasible, Stage 2 (76 violations) |
| prob_38 | 235,208,873 | 195 / 195 | infeasible, Stage 2 (252 violations) | 124 / 124 | infeasible, Stage 2 (237 violations) |

Raw artifact: `dev/results/r11_xpress_sign_realization.json`.

The harness initially labeled this an implementation-validity failure because its predeclared
gate required feasible candidates. Inspection shows the harness completed correctly: it called
the production `_apply_bay_hints` and official `check_feasibility`, and the contradiction is in
the production mechanism. `_apply_bay_hints` counts placements accepted by `_try_place_block`,
but the resulting multi-move state can violate Stage-2 crane-entry feasibility.

Under `_phase_gurobi`'s actual keep-best gate, every infeasible candidate is rejected. Treating a
rejected candidate as retention of the shared baseline makes all three effective raw-versus-
official outcomes ties.

**Verdict**

**FAIL downstream for this exact realization implementation.** Correcting the preference sign
does not produce a measurable solver change because the shared large-hint realization path is
rejected. This experiment does not establish which coefficient is better under a feasibility-
preserving realization method.

## 2026-07-06 — R1.2 incremental feasibility gate for Xpress hint realization

**Hypothesis**

Phase-1.5 hint realization becomes globally feasible if each proposed insertion is subjected to
the same `_incr_feasible_insert` gate already required by the reinsertion engine.

**Why previous experiments did not answer it**

R1.1b established that `_apply_bay_hints` can return a large reported move count while producing
a Stage-2-infeasible state. Code inspection then found the precise discrepancy: `_try_place_block`
checks the moved block's own slot, while `_incr_feasible_insert` additionally checks whether the
new block obstructs every already-scheduled block's future entry and exit. The engine calls both;
`_apply_bay_hints` called only the first.

**Implementation**

Added `dev/xpress_hint_feasibility.py`; no submission source changed. It solves one official-sign
Xpress model per shared baseline, then realizes that identical assignment twice. The sole
difference is rejection of a proposed insertion when `_incr_feasible_insert` returns false.
Candidate ordering, candidate generation, baseline, MIP solution, and time limits are shared.

**Results**

| instance | baseline obj | unchecked result | checked target moves / gate rejects | checked result | production adoption |
|---|---:|---|---:|---:|---|
| prob_1 | 271,451 | feasible unchanged | 0 / 0 | 271,451 | tie/no-op |
| prob_21 | 2,011,853 | infeasible | 53 / 5 | 16,498,871 | rejected as worse |
| prob_38 | 226,942,413 | infeasible | 86 / 32 | 202,503,377 | accepted, −10.77% |

Every checked state passed the official full feasibility check. Nonzero Xpress-directed movement
survived on two instances. prob_38 strictly improved immediately; prob_21 remained feasible but
was much worse and would be rejected by the existing keep-best gate.

Raw artifact: `dev/results/r12_xpress_hint_feasibility.json`.

**Kill gates**

- Mechanism gate: all three checked states feasible and at least one nonzero realization — passed.
- Competition gate: at least one checked state strictly beats its shared baseline — passed.

**Conservative interpretation**

The experiment validates one missing correctness gate and shows immediate value on one dense
instance. It does not establish a final-pipeline gain: only three baselines were tested, only one
candidate was adopted, and the downstream engine may erase or reverse the prob_38 advantage.

**Verdict**

**PASS.** Proceed to a fixed-work downstream-engine comparison before modifying production.

## 2026-07-06 — R1.3 fixed-work engine test of checked Xpress seed

**Hypothesis**

The immediate prob_38 improvement from the feasibility-checked, official-sign Xpress seed
survives equal deterministic reinsertion-engine work.

**Implementation**

Added `dev/xpress_seed_engine.py`; no submission source changed. A single prob_38 baseline and
Xpress assignment are shared. The checked Xpress state is adopted only because it strictly beats
that baseline. The two engine arms use:

- `OGC_MAX_OUTER=2`;
- `OGC_SLICE_PASSES=2`;
- plateau disabled;
- restarts disabled; and
- separate cleared geometry/block memo state.

Thus Xpress solve time is excluded and both starts receive the same bounded descent work.

**Results**

| arm | pre-engine objective | post-engine objective | engine time |
|---|---:|---:|---:|
| baseline start | 221,635,879 | 57,354,075 | 20.13s |
| checked Xpress start | 193,570,796 | 64,605,095 | 20.98s |

Both post-engine solutions passed the official full feasibility check. The Xpress seed was 12.7%
better immediately, but 12.6% worse after equal engine work.

Raw artifact: `dev/results/r13_xpress_seed_engine_prob38.json`.

**Kill gate**

Failed: the Xpress-start post-engine objective did not beat the baseline-start post-engine
objective.

**Conservative interpretation**

This disproves the claim that the observed immediate prob_38 seed advantage automatically
survives the current engine's early descent. It tests one baseline and one fixed-work depth; it
does not rule out the Xpress backend, the assignment-model family, other instances, or deeper
time-budgeted behavior. Known depth inversions elsewhere in the repository make extrapolating
from two outer iterations unsafe.

**Verdict**

**FAIL for this exact seed/use pattern. Do not integrate production Phase-1.5 from this evidence.**

## 2026-07-06 — R1.4 faithful raw-objective Xpress seed

**Hypothesis**

A faithful raw-objective Xpress replacement for the former Gurobi model, combined with the
validated incremental-feasibility realization gate, survives equal deterministic engine work on
prob_38.

**Why R1.3 did not answer it**

R1.3 used the corrected official preference penalty. This run changes only the coefficient mode
to the current model's raw chosen preference; all baseline, realization, keep-best, and fixed-work
engine procedures are unchanged.

**Results**

| arm | pre-engine objective | post-engine objective | engine time |
|---|---:|---:|---:|
| baseline start | 235,195,540 | 57,453,068 | 15.63s |
| checked raw-Xpress start | 206,552,138 | 70,620,794 | 35.72s |

The checked Xpress seed was 12.2% better immediately and therefore adopted. After equal
two-outer/two-pass engine work it was 22.9% worse. Both final states were feasible. The same work
units also cost 2.28x as much wall time from the Xpress state.

Raw artifact: `dev/results/r14_xpress_raw_seed_engine_prob38.json`.

**Kill gate and verdict**

Failed. Together R1.3 and R1.4 show that neither tested preference coefficient preserves its
immediate prob_38 advantage through shallow equal-work descent. This does not reject Xpress as a
backend. It rejects enabling this Phase-1.5 seed path without new evidence.

## 2026-07-06 — R2.1 timing-domain coverage oracle

**Hypothesis**

Within the exact bay, orientation, and capped placement candidates generated by production,
integer entry times outside `{release} ∪ {existing exits}` contain fully feasible strict-improving
insertions missed by the reinsertion engine.

**Implementation**

Added `dev/timing_domain_oracle.py`; no submission source changed. For each sampled tardy target,
the harness removes the block exactly as the engine does and compares:

1. actual `_try_place_block` followed by the engine's `_incr_feasible_insert` gate;
2. every production event time, each passed through `_incr_feasible_insert`; and
3. every integer entry from release through the relevant bay's last scheduled exit.

All three domains share the production bays, orientations, `_gen_candidates` output, exact
duration, placement score, and state. Every returned insertion is rebuilt and passed through the
official full checker.

**Tool gate**

A prob_1 smoke target returned the identical assignment and objective under actual, exhaustive
event, and exhaustive integer timing. The stratified run had no full-check failure.

**Stratified sample**

Eight instances: prob_1, 5, 13, 21, 26, 31, 38, and 40. Up to ten most-tardy blocks per captured
feasible baseline; 55 targets existed.

- non-production integer time better than exhaustive production events: **0/55**;
- integer oracle selected a non-production time: **0/55**;
- exhaustive event domain found a usable insertion when actual production returned none: **5/55**;
- those event-domain recoveries that strictly improved the incumbent: **4/55**.

Strict recoveries:

| instance | block | incumbent | exhaustive-event insertion | entry |
|---|---:|---:|---:|---:|
| prob_31 | 109 | 17,503,350 | 16,813,300 | 41 |
| prob_38 | 139 | 227,022,411 | 220,213,079 | 58 |
| prob_40 | 188 | 9,232,101 | 8,897,588 | 104 |
| prob_40 | 23 | 9,232,101 | 8,974,429 | 101 |

All four passed the official full feasibility check.

Raw artifacts:

- `dev/results/r21_timing_oracle_smoke.json`
- `dev/results/r21_timing_oracle_screen.json`
- `dev/results/r21_timing_oracle_stratified.json`

**Interpretation**

The proposed unrestricted-integer timing hypothesis is not supported in this sample. The existing
event set matched exhaustive integers for every target, so this evidence does not justify a richer
integer-time representation.

However, the production procedure does not exhaust its own event/candidate domain.
`_try_place_block` scores the first locally feasible slot for each placement and returns one global
winner; the engine then applies `_incr_feasible_insert` only to that winner. If it fails, the move
is discarded instead of trying another existing event/candidate. Exhaustive event timing recovered
four strict improvements without adding any new time value.

**Verdict**

**NEGATIVE for omitted integer times; POSITIVE for incomplete traversal of the existing event
domain.** The next smallest experiment is R2.1b: after comprehensive-gate rejection, continue
within the current event/candidate domain. Do not implement unrestricted integer timing.

## 2026-07-06 — R2.1b event-domain fallback after gate rejection

**Hypothesis**

When production's selected assignment fails `_incr_feasible_insert`, continuing over the same
capped placement candidates and existing production event times improves fixed-work reinsertion
results.

**Implementation**

Added `dev/r21b_event_fallback.py`; no submission source changed. A dev-only wrapper is active
only inside `_reinsertion_sweep`. It first runs production unchanged. On comprehensive-gate
rejection only, it enumerates the same `_gen_candidates` placements and
`{release} ∪ {existing exits}` times, substitutes the best comprehensively feasible assignment,
and lets the existing strict objective acceptance logic decide whether to keep it.

Control and challenger share one baseline and use two outer iterations, two sweep passes,
plateau off, and restarts off.

**Mechanism smoke**

prob_38 produced 44 gate rejections and 44 feasible substitutions. Objective improved from
57,453,068 to 56,659,188 (−1.38%), while fixed-work engine time increased from 15.25s to 35.04s.

**Predeclared three-instance gate**

| instance | control | challenger | delta | control time | challenger time | substitutions |
|---|---:|---:|---:|---:|---:|---:|
| prob_31 | 14,195,141 | 14,405,820 | +1.48% | 6.59s | 16.03s | 42 |
| prob_38 | 57,411,391 | 56,798,821 | −1.07% | 23.05s | 34.15s | 53 |
| prob_40 | 3,439,700 | 3,351,023 | −2.58% | 35.17s | 71.78s | 160 |

Every final solution passed the official checker. The challenger won two instances but materially
regressed prob_31 and cost 1.48–2.43x as much wall time for the same bounded work.

Raw artifacts:

- `dev/results/r21b_event_fallback_smoke38.json`
- `dev/results/r21b_event_fallback_fixedwork.json`

**Kill gates**

- Mechanism/research gate: **passed.** The fallback triggered reliably, preserved feasibility,
  and improved two of three fixed-work results, including −2.58% on prob_40.
- Competition-integration gate: **failed.** The predeclared requirement was at least two wins
  with no regression above 1%; prob_31 regressed 1.48%. The current Python oracle also costs
  1.48–2.43x as much wall time, so it is not ready for an equal-time production A/B.

**Interpretation**

The R2.1 oracle recoveries are real and sometimes useful. Accepting additional strict-descent
moves changes the trajectory, however, and the exhaustive Python implementation does not dominate
the current move filter. The result is positive evidence for the existing event-domain opportunity,
but insufficient evidence for shipping this implementation. Designing a selective policy would be
a new heuristic; reducing the cost while preserving identical fallback choices would be a separate
implementation experiment.

**Verdict**

**MIXED POSITIVE. Preserve as a live optimization opportunity, but do not integrate the current
implementation. Move to R2.2 under the competition priority order.**

## 2026-07-06 — R2.2 same-time operation-order oracle

**Hypothesis**

A production-selected insertion rejected by the conservative incremental checker is a strict
improvement that becomes feasible under a legal within-type ordering of simultaneous operations.

**Implementation**

Added `dev/r22_order_oracle.py`; no submission source changed. For each sampled tardy block, the
oracle:

1. removes it from a captured feasible state;
2. obtains the unchanged production `_try_place_block` proposal;
3. retains only proposals rejected by `_incr_feasible_insert`;
4. preserves bay, position, orientation, entry, exit, and duration;
5. enumerates within-type permutations only at the proposal's tied entry/exit timestamps;
6. keeps EXIT-before-ENTRY mandatory; and
7. validates every candidate ordering with the official full checker.

The default block-ID ordering is included in the enumeration and checked as a tool-validity
condition.

**Results**

Eight-instance stratified sample, up to 25 tardy targets per instance:

- production proposals tested: 124;
- incremental-check rejections: 23;
- order-independent Stage-2/3 rejections: 21;
- alternative legal-order recoveries: 2;
- strict-improving recoveries: 2;
- permutation-cap hits: 0;
- default-order coverage failures: 0.

| instance | block | incumbent | recovered | delta | tied times | orders checked / total |
|---|---:|---:|---:|---:|---|---:|
| prob_38 | 83 | 246,752,329 | 242,049,903 | −1.91% | 72, 94 | 2 / 72 |
| prob_40 | 177 | 9,232,101 | 9,064,463 | −1.82% | 91, 119 | 49 / 864 |

Both default block-ID serializations failed Stage 5. Both alternative serializations passed all
five official stages. Thus these are genuine operation-order recoveries, not cases where the
incremental checker rejected an already-feasible default solution.

Raw artifacts:

- `dev/results/r22_order_oracle_smoke38.json`
- `dev/results/r22_order_oracle_stratified.json`

**Kill gate**

Passed at the oracle level: at least one fully checked strict improvement was recovered, and all
enumerations were complete within the cap.

**Conservative interpretation**

The fixed block-ID operation order is a real representational restriction, but observed incidence
is low: 2/124 sampled proposals. This result does not establish downstream engine benefit.
Production assignments currently do not retain operation-order decisions, so accepting one such
move requires order metadata to survive later state mutations and final serialization.

**Verdict**

**POSITIVE ORACLE.** The next smallest experiment is R2.2b: represent order only at tied
timestamps, replay the two recovered moves through subsequent fixed engine work, and verify that
the metadata remains feasible. Do not generalize to a global event-state rewrite.

## 2026-07-06 — R2.2b tied-order state through fixed engine work

**Hypothesis**

Minimal tied-timestamp order metadata can preserve an R2.2 oracle recovery through subsequent
engine mutations and final serialization, producing a feasible fixed-work result that retains
competition value.

**Implementation**

Extended the R2.2 oracle artifact with canonical captured solutions and recovered local operation
orders. Added `dev/r22b_order_state.py`; no submission source changed.

The dev serializer:

- overrides order only at recovered tied timestamps;
- preserves mandatory EXIT-before-ENTRY;
- retains saved relative order for operations still at that timestamp;
- prunes operations that moved away; and
- appends newly arriving operations in deterministic production order.

Control starts from the exact captured baseline. Challenger starts from the strict-improving
order-sensitive assignment. Both receive two outer iterations, two sweep passes, no plateau, and
no restarts.

Artifact replay exposed a diagnostic issue: JSON `sort_keys=True` lexicographically orders time
keys, while the official checker reconstructs assignments in dictionary iteration order. The
loader restores numeric time-key order to match live solver output. This was an artifact replay
failure, not a solver-hypothesis result.

**Results**

| instance | recovered block | control final | challenger final | delta | control time | challenger time |
|---|---:|---:|---:|---:|---:|---:|
| prob_38 | 83 | 57,453,068 | 57,481,756 | +0.05% | 15.27s | 16.76s |
| prob_40 | 188 | 3,536,597 | 3,496,441 | −1.14% | 31.12s | 22.69s |
| prob_40 | 23 | 3,536,597 | 3,498,269 | −1.08% | 30.80s | 19.32s |
| prob_40 | 177 | 3,536,597 | 3,510,688 | −0.73% | 31.00s | 29.90s |

All pre-engine recovered states and all final states passed the official checker. Saved operation
order remained partially active in every final solution except one of block 177's two timestamps,
where all saved operations moved away and the override correctly became inert.

Raw artifacts:

- `dev/results/r22b_order_captures_3840_v2.json`
- `dev/results/r22b_order_state_fixedwork.json`

**Kill gate**

Passed: three wins, one 0.05% loss, no regression above 1%, and no feasibility failure.

**Conservative interpretation**

Explicit local order state survives normal engine mutation and retains a modest prob_40 advantage.
This is stronger than the R2.2 oracle alone. It still does not provide an online discovery
mechanism: the challenger was initialized from an oracle-identified move. The three prob_40 cases
share one captured baseline and therefore are not three independent instance-level replications.

**Verdict**

**PASS at fixed work.** The next experiment is R2.2c: trigger order enumeration online only when
a tied production proposal fails the incremental gate, carry the local metadata, and run an
equal-time A/B. No production integration before that gate.

## 2026-07-06 — R2.2c online tied-order recovery, equal time

**Hypothesis**

Online order enumeration, triggered only when a tied production proposal fails the comprehensive
incremental gate, improves equal-time engine outcomes while preserving final feasibility.

**Implementation**

Added `dev/r22c_online_order.py`; no submission source changed. The challenger copies the
production reinsertion sweep and changes only its rejected-candidate branch:

- proposals without a tied entry/exit event remain unchanged;
- tied proposals whose default serialization fails Stage 5 enumerate legal within-type orders;
- groups above 1,000 legal orders are skipped;
- each enumeration is capped at one second and the global engine deadline;
- the existing approximate strict-improvement gate still decides acceptance; and
- local order metadata is committed only for accepted recoveries.

An initial smoke implementation lacked deadline checks inside permutation enumeration. Its
nominal 30-second challenger took 107.8 seconds and was discarded as invalid evidence. The
deadline-corrected smoke completed in 30.3 seconds with a 0.74% loss, inside the predeclared
1% tolerance, and justified the full gate.

**Equal-time gate**

Shared captured states, 60 seconds per arm:

| instance | control | challenger | delta | control time | challenger time | accepted recoveries |
|---|---:|---:|---:|---:|---:|---:|
| prob_31 | 14,008,409 | 13,690,334 | −2.27% | 10.25s | 16.28s | 1 |
| prob_38 | 57,633,409 | 57,223,266 | −0.71% | 27.02s | 33.01s | 1 |
| prob_40 | 3,454,580 | 3,421,202 | −0.97% | 41.72s | 60.33s | 4 |

All final solutions passed the official checker. Aggregate sign: 3 wins, 0 ties, 0 losses.

Raw artifacts:

- `dev/results/r22c_online_order_smoke40.json` — invalid, pre-deadline-fix diagnostic;
- `dev/results/r22c_online_order_smoke40_deadline.json`;
- `dev/results/r22c_online_order_equal60.json`.

**Kill gate**

Passed: online recoveries were accepted, all three instances improved, no regression exceeded
1%, and every final state was feasible.

**Conservative interpretation**

This is a small but consistent local gain on three hard captured states, not a full-pipeline
replicated result. prob_31 and prob_38 converged before their 60-second allowance; prob_40 used
the full allowance. The implementation is deadline-safe after correction.

**Verdict**

**PASS FOR PRODUCTION INTEGRATION.** Integrate only the tied-order mechanism into v42, then run
full feasibility, deterministic fixed-work identity with the feature disabled, and paired
full-pipeline regression gates before packaging.

**Board update after v42 submission**

v42 was submitted before the paired full-pipeline regression gate above was completed. The board
result was mixed rather than production-safe:

| cell | v39 | v42 | delta |
|---|---:|---:|---:|
| P1 | 11,280 | 11,280 | 0.00% |
| P2 | 54,696 | 54,696 | 0.00% |
| P3 | 335,556 | 369,614 | +10.15% |
| P4 | 8,452,129 | 8,164,724 | -3.40% |
| P5 | 22,343,786 | 22,566,206 | +1.00% |
| P6 | 50,178,384 | 49,226,908 | -1.90% |

The submitted zip matched the local `archive/submissions/submission_v42/` tree. Therefore this was not a stale-zip
failure. Conservative interpretation: R2.2c found real local opportunity, but the always-on
production integration changed the full wall-clock-coupled trajectory and regressed P3/P5. Treat
R2.2c as a mixed board result, not as a safe default production feature.

## 2026-07-07 — R2.3a candidate-cap attribution audit

**Hypothesis**

The engine's cap-16 candidate ranking can discard placements that `_try_place_block` would score
better if the complete existing bounding-box-contact candidate set were evaluated at the same
search state.

**Implementation**

Added `dev/r23_candidate_cap_audit.py`. This changes no submission source. The harness wraps
`_try_place_block` during engine-only runs from the trivial feasible state. For audited placement
calls it:

- computes the normal cap-16 production result;
- computes the complete existing candidate set from `bg._candidate_positions`;
- evaluates both with the same `_scan_candidates` scorer and slot semantics;
- records only cases where the complete set returns a lower placement score than cap-16; and
- returns the cap-16 result to preserve the tested production decision.

An initial run was discarded as invalid because orientations below `MIN_FULL` were skipped for
both production and full-set evaluation, which could alter the cap result. The corrected harness
always evaluates the production cap path and applies `MIN_FULL` only to the extra full-set audit.

**Corrected attribution run**

Configuration: `archive/submissions/submission_v39`, `OGC_GUROBI=0`, `OGC_CPSAT=0`, engine-only from trivial feasible,
30 seconds per instance, first 150 `_try_place_block` calls audited, `MIN_FULL=17`.

| instance | audited calls | evaluated orientations | truncation errors | max placement-score delta | mean delta | worst recovered rank | final feasible |
|---|---:|---:|---:|---:|---:|---:|---|
| prob_31 | 150 | 3,171 | 82 | 639,984.0008 | 114,462.6521 | 415 | yes |
| prob_38 | 150 | 2,927 | 87 | 397,574.0893 | 8,855.1599 | 432 | yes |
| prob_40 | 150 | 1,941 | 75 | 3,002.3534 | 69.4966 | 250 | yes |

Raw artifact: `dev/results/r23_candidate_cap_audit_30s_corrected.json`.
Discarded invalid artifact: `dev/results/r23_candidate_cap_audit_30s.json`.

**Conservative interpretation**

The cap-16 attribution hypothesis passes: below-rank-16 candidates frequently beat the production
candidate under the production placement scorer. This is not yet evidence that raising or changing
the cap improves the solver. The harness does not prove that the below-cap candidate survives
`_incr_feasible_insert`, the caller's strict approximate-objective gate, or the full production
pipeline's wall-clock opportunity cost. Many examples are tiny tie-break deltas; some are material
tardiness-score deltas.

**Verdict**

**POSITIVE ATTRIBUTION ONLY.** The next smallest experiment is R2.3b: in a fixed-work engine replay,
allow full candidate evaluation only for a bounded number of audited calls where R2.3a finds a
strictly better below-cap placement, then measure whether those replacements survive the existing
incremental and objective gates. Do not raise `OGC_MAX_CAND` globally or integrate a production
change from R2.3a alone.

## 2026-07-07 — R2.3b below-cap replacement replay

**Hypothesis**

Some R2.3a below-cap placements are not merely local scorer artifacts. If returned to the existing
engine, they will survive the normal incremental feasibility and strict approximate-objective gates
and improve fixed-work output.

**Implementation**

Added `dev/r23b_candidate_replay.py`. This changes no submission source. The challenger wraps
`_try_place_block` and, for a bounded number of calls, returns the complete candidate set's best
placement instead of the cap-16 placement when the full-set placement score is lower by at least
`MIN_DELTA`. The caller's existing `_incr_feasible_insert` and global objective gates remain
unchanged.

The first implementation attempted to load control and challenger modules in one process and
segfaulted with the compiled extensions. The harness was corrected to run exactly one arm per
process, matching the repository's existing compiled-submission A/B practice. Parallel control and
challenger processes also produced intermittent extension crashes, so the final measurements below
were run serially.

**Smoke: first five any-delta replacements**

Configuration: `archive/submissions/submission_v39`, prob31, `OGC_MAX_OUTER=1`, `OGC_SLICE_PASSES=1`,
`OGC_PLATEAU=0`, no restarts, no Gurobi/CP, `MAX_REPLACEMENTS=5`, `MIN_DELTA=1e-6`.

| arm | objective | Z1 | elapsed | notes |
|---|---:|---:|---:|---|
| control | 20,478,937 | 1,348 | 7.75s | normal cap-16 |
| challenger | 22,301,293 | 1,474 | 43.01s | 5 replacements, all tiny deltas around 1e-4 |

**Material-delta replay**

Configuration: same fixed one-outer replay, `MAX_REPLACEMENTS=5`, `MIN_DELTA=1000`.

| instance | control obj | challenger obj | delta | control Z1 | challenger Z1 | challenger elapsed | replacements |
|---|---:|---:|---:|---:|---:|---:|---:|
| prob31 | 20,478,937 | 20,799,857 | +320,920 | 1,348 | 1,364 | 74.71s | 5 |
| prob38 | 82,097,191 | 83,845,383 | +1,748,192 | 6,043 | 6,169 | 180.24s | 5 |

prob38 challenger reached the 180-second deadline; prob31 did not. In both cases the result was
worse despite using large placement-score deltas. The replacements were feasible enough to produce
final feasible solutions, but they did not improve the fixed-work engine outcome.

**Conservative interpretation**

R2.3a's truncation error is real, but direct full-set substitution is not a safe improvement. The
production cap is not just a cheap approximation to `_try_place_block`; it is part of the engine's
trajectory bias. Lower placement score at a single call can push the search into a worse sequence,
and full-set evaluation has severe opportunity cost.

This does not disprove all candidate-ranking work. It disproves this exact implementation:
"when full-set score is lower, return it." Any future candidate work must be more selective than
full-set best substitution and must include an opportunity-cost gate from the start.

**Verdict**

**FAIL for direct implementation.** Do not raise `OGC_MAX_CAND` globally and do not integrate
full-candidate fallback. R2.3 remains useful as evidence that cap-16 is an intentional trajectory
bias, not merely a harmless speed shortcut. Move to the next unresolved research gate rather than
trying more cap variants without a new selection principle.

## 2026-07-07 — R3.1 CP-SAT provenance/proof audit

**Hypothesis**

Previous CP conclusions were interpreted too strongly because production and some research CP
paths did not preserve enough proof metadata. In particular, “CP proved local optimality” may mean
only that one restricted finite model was optimal, not that a broader repair family is closed.

**Implementation**

Added `dev/r31_cp_provenance.py`. This changes no submission source. The harness reconstructs:

- the production within-bay `cpsat_repair.py` model; and
- the experimental cross-bay `dev/xbay_repair.py` model.

For each selected window it records solver status, objective, best bound, window IDs, frozen
block counts, candidate counts, horizon, model scope, model objective, and the official
`check_feasibility` objective after applying the CP incumbent.

**Code audit findings**

- `archive/submissions/submission_v39/cpsat_repair.py::_solve_window` accepts both `OPTIMAL` and `FEASIBLE`, but
  returns only `{bid: (x, y, oi, entry, exit)}`. It discards status, bound, solver objective,
  candidate counts, selected/frozen block IDs, and horizon.
- `dev/xbay_repair.py::_solve_window_xbay` prints status/objective/bound/relocated only when
  `XBAY_DEBUG` is set. It still returns only the extracted incumbent.
- Therefore production logs alone cannot justify optimality language. Any proof claim must come
  from a reconstructed/debug run with status and model scope recorded.

**Representative provenance run**

Configuration: `archive/submissions/submission_v39`, engine-only incumbent from trivial feasible, `OGC_GUROBI=0`,
`OGC_CPSAT=0`, `CPSAT_T=20`, within-bay `WIN=15 CANDS=6`, cross-bay `XWIN=8 XCANDS=8 ALT=1 DST=0`.

Raw artifacts:

- `dev/results/r31_cp_provenance_smoke.json`
- `dev/results/r31_cp_provenance_31_38_40.json`
- `dev/results/r31_cp_provenance_prob38_180.json`

60-second engine incumbents:

| instance | base obj | within status | within applied obj | within changed | cross status | cross applied obj | relocated |
|---|---:|---|---:|---:|---|---:|---:|
| prob31 | 20,061,773 | OPTIMAL | 20,008,441 | 3/15 | OPTIMAL | 20,061,773 | 0/8 |
| prob38 | 2,873,426,914 | FEASIBLE | 1,984,689,133 | 15/15 | OPTIMAL | 2,371,280,450 | 4/8 |
| prob40 | 457,069,696 | OPTIMAL | 407,431,556 | 15/15 | OPTIMAL | 428,948,547 | 5/8 |

180-second prob38 engine incumbent:

| base obj | within status | within applied obj | within changed | cross status | cross applied obj | relocated |
|---:|---|---:|---:|---|---:|---:|
| 74,064,365 | OPTIMAL | 73,717,707 | 3/15 | OPTIMAL | 74,064,365 | 0/8 |

**Conservative interpretation**

1. The historical broad statement “CP proves local repair is dead/capped” is too strong.
   On 60-second engine incumbents, both within-bay and cross-bay CP can find large official
   improvements. That mostly proves the incumbent was not converged, but it invalidates any
   state-independent closure claim.

2. The cross-bay no-move claim is supported only for the exact finite model and state tested.
   On the 180-second prob38 incumbent, cross-bay CP was `OPTIMAL`, selected 8 source-window
   blocks, offered 72 total candidates across 2 candidate bays, froze all exterior blocks, and
   found 0 relocations / 0 official improvement. The justified statement is:

   > This exact finite cross-bay model found no improving relocation for this incumbent.

   It does not prove global cross-bay optimality, full-grid optimality, or closure of all
   cross-bay repair formulations.

3. Within-bay CP remains marginally alive even on the 180-second prob38 incumbent: the exact
   restricted model was `OPTIMAL` and applying its solution improved the official objective from
   74,064,365 to 73,717,707 (-0.47%). This is small but nonzero. The old “within-bay CP is
   completely capped” conclusion should be weakened to “within-bay CP has small residual local
   headroom on this tested incumbent and must be judged against opportunity cost.”

4. The production CP model objective is not the full objective. Within-bay CP minimizes selected
   window tardiness only. Cross-bay CP minimizes `w1*window tardiness + w3*window preference`
   and omits Z2 from the model, relying on the official full-check gate afterward.

**Verdict**

**PROVENANCE RESTORED; OLD CLAIMS WEAKENED.** Keep CP proof language model-scoped:
`OPTIMAL` means only optimal inside the selected finite candidate model with frozen exterior
blocks and the stated objective. Do not call local repair globally dead. For competition work,
the actionable question is not “can CP improve?”—it can on some states—but whether reserving time
for it beats using that time for Phase 4/engine on the board.

The next unresolved gate should be R5.1 opportunity-cost ablation: test CP/retime/xbay tail
reserves as displaced-work decisions, not as isolated local-improvement oracles.

## 2026-07-07 — R5.1 tail opportunity-cost ablation

**Hypothesis**

Tail phases must be judged by opportunity cost, not by isolated local improvement. A CP/xbay/retime
phase can be locally monotone yet still lose if the reserved time displaces more valuable Phase-4 or
engine work.

**Implementation**

Added `dev/r51_tail_ablation.py`. This changes no submission source. The harness runs the same
submission in fresh Python processes with one environment change at a time and compares official
objectives.

**60-second screen**

Configuration: `archive/submissions/submission_v39`, `OGC_GUROBI=0`, instances prob31/38/40, one repeat.

`OGC_CPSAT=0`:

| instance | default | variant | delta |
|---|---:|---:|---:|
| prob31 | 14,008,409 | 14,008,409 | 0.00% |
| prob38 | 56,561,470 | 56,131,361 | -0.76% |
| prob40 | 3,346,442 | 3,495,111 | +4.44% |

`OGC_XBAY=0`:

| instance | default | variant | delta |
|---|---:|---:|---:|
| prob31 | 14,008,409 | 14,008,409 | 0.00% |
| prob38 | 56,926,217 | 57,010,986 | +0.15% |
| prob40 | 3,459,638 | 3,582,968 | +3.56% |

**300-second CP-SAT ablation**

Configuration: `archive/submissions/submission_v39`, `OGC_GUROBI=0`, `OGC_CPSAT=0`, instances prob31/38/40,
one repeat.

| instance | default | CP disabled | delta |
|---|---:|---:|---:|
| prob31 | 13,863,710 | 13,863,710 | 0.00% |
| prob38 | 56,270,756 | 56,270,756 | 0.00% |
| prob40 | 3,210,165 | 3,210,165 | 0.00% |

Raw artifacts:

- `dev/results/r51_tail_ablation_smoke.json`
- `dev/results/r51_default_vs_no_cpsat_60.json`
- `dev/results/r51_default_vs_no_xbay_60.json`
- `dev/results/r51_default_vs_no_cpsat_300.json`

**Conservative interpretation**

- CP-SAT is not a demonstrated positive contributor at 300 seconds on these local hard instances.
  Disabling it produced byte-identical objectives and solution hashes for prob31/38/40.
- At 60 seconds, CP-SAT was mixed: harmful on prob38, helpful on prob40, tied on prob31. This
  confirms budget dependence and invalidates any 60-second production conclusion.
- XBAY should not be disabled based on current evidence. The 60-second ablation was tie/worse when
  disabled, especially prob40.
- CP retiming remains default-off and was not tested here as a production candidate.

**Verdict**

**CP-SAT default-off is safe on the tested 300-second hard instances but not a proven objective
improvement.** For v43, the only low-risk integration from the recent experiments is a conservative
configuration cleanup: start from v39, exclude R2.2c, keep XBAY on, keep CP retiming off, and set
CP-SAT off by default only if we value removing an inert tail dependency over preserving exact
v39 behavior. Do not integrate R2.3 direct candidate fallback.

## 2026-07-07 — R2.3c rejection-only deeper candidate recovery

**Hypothesis**

Cap-16 is useful as the default trajectory, but after the normal cap-16 proposal fails the
existing engine gates, a bounded search of below-cap candidates may recover accepted improving
moves without disturbing successful cap-16 decisions.

**Implementation**

Added an opt-in implementation to `archive/submissions/submission_v43/myalgorithm.py` only. It starts from v39 and
does not modify `baseline_greedy.py` or `utils.py`.

Mechanism:

- normal `_try_place_block` runs first;
- if the normal proposal is `None` or fails `_incr_feasible_insert`, recovery inspects ranks
  17 through `OGC_CAND_RECOVERY_CAP` of the same production-ranked candidate list;
- each deeper candidate is scored with the same `_scan_candidates` path;
- at most `OGC_CAND_RECOVERY_TRIALS` candidates are tested;
- the normal `_incr_feasible_insert` and strict approximate-objective gate still decide adoption.

Feature-off identity passed:

| instance | settings | result |
|---|---|---|
| prob31 | fixed engine work, recovery off | `Z1=1314 obj=19941972` |
| prob38 | fixed engine work, recovery off | `Z1=5533 obj=75339149` |

**Fixed-work feature-on gate**

Configuration: `T=45`, `OGC_MAX_OUTER=2`, `OGC_SLICE_PASSES=2`, `OGC_PLATEAU=0`,
`OGC_RESTARTS=0`, `OGC_GUROBI=0`, `OGC_CPSAT=0`.

| instance | recovery off | recovery on | delta |
|---|---:|---:|---:|
| prob31 | 19,941,972 | 19,335,207 | -3.04% |
| prob38 | 75,339,149 | 76,652,752 | +1.74% |
| prob40 | 3,929,503 | 4,131,451 | +5.14% |
| prob26 | 22,614,381 | 24,764,639 | +9.51% |

A narrower variant on prob38 (`OGC_CAND_RECOVERY_CAP=32`, `OGC_CAND_RECOVERY_TRIALS=4`) was worse:
`79,677,297` versus the `75,339,149` control.

**Conservative interpretation**

The rejection-only idea is materially different from R2.3b and can produce a real win, as prob31
shows. But the implementation is not production-safe: three of four tested fixed-work instances
regressed, including both dense hard instances. The losses are too large to attribute to harmless
noise.

This falsifies the current R2.3c realization, not the entire candidate-ranking family. The likely
issue is that below-cap candidates are not merely late alternatives; they change the engine's
packing trajectory in ways the local score does not predict.

**Verdict**

**FAIL FOR PRODUCTION.** Keep `OGC_CAND_RECOVERY` default off. Do not submit v43 with this enabled.
Do not retry rejection-only deep recovery without a new selection signal that predicts downstream
trajectory quality, not just local placement score.

## 2026-07-06 — R0.1 corrected work-unit instrumentation

**Hypothesis**

A diagnostic harness that applies configuration before importing `myalgorithm` and wraps the
actual work-unit boundaries can record engine sweeps/outers and Phase-4 restart decisions without
changing decisions under deterministic fixed-state work limits.

**Implementation**

Added `dev/trace_work_units.py`. It changes no submission source. The harness wraps:

- `_reinsertion_sweep`;
- `_post_sweep_passes`;
- `_engine_phase`;
- `_restart_variant`;
- `_skip_rebuild`; and
- major phase entry points for timing reconciliation.

It preserves the original return contracts. It also supports an engine-only mode from a fixed
solution, which removes baseline wall-clock variation from the instrumentation identity test.
Use the active project Python. The earlier local crash was caused by loading stale cp312 compiled
extension blobs under Python 3.14; that was an environment failure, not a solver result.

**Why the previous experiments did not answer the hypothesis**

- `measure_convergence.py` imports `myalgorithm` before changing `OGC_MAX_OUTER`, so the requested
  values do not update the module constant.
- `profile_phase4.py` wraps the whole Phase-4 call once rather than individual restarts.
- `profile_engine.py` incorrectly unpacks `_engine_phase` as `(best_sol, best_obj)` even though it
  returns only an objective value.

**Tool validation**

- `OGC_MAX_OUTER=1` versus `3`, applied before import, changed observed outer counts on prob_1
  from 1 to 2 before convergence and on a fixed prob_40 state from 1 to 2.
- Traced versus control full-pipeline runs were solution-hash identical on prob_1 and prob_26.
- Fixed-state traced versus control engine runs were solution-hash identical on prob_38 and
  prob_40.
- A capped prob_1 restart run recorded two executed variants separately; prob_40 at 60 seconds
  recorded three rebuild decisions as skipped and zero variants executed.
- Top-level phase timing accounted for 99.2–99.9% of elapsed time on the six required traces.

Full-pipeline traced/control runs on prob_38 and prob_40 were not identical. The divergence was
already present in the baseline result before the traced engine boundaries, and both runs were
wall-clock limited. Fixed-state engine comparisons were identical. Classification:
**insufficient deterministic control for full-pipeline identity**, not an instrumentation decision
mismatch.

**Required trace results**

Configuration: v39, `PYTHONHASHSEED=0`, commercial and CP/cross-bay tail phases disabled,
`OGC_MAX_OUTER=3`, `OGC_MAX_RESTARTS=3`, serial execution.

| instance | budget | final obj | Z1 | main-engine accepted moves by outer | Phase-4 decisions | Phase-4 result | timing covered |
|---|---:|---:|---:|---|---|---|---:|
| prob_26 | 60s | 16,667,956 | 1,196 | 15, 0 | cur0 executed | timed out | 99.63% |
| prob_26 | 180s | 16,667,956 | 1,196 | 15, 0 | cur0, cur1 executed | both feasible candidates worse than incumbent | 99.89% |
| prob_38 | 60s | 57,300,245 | 4,171 | 79, 14, 0 | cur0 executed | timed out | 99.52% |
| prob_38 | 180s | 56,270,756 | 4,110 | 25, 0 | cur0 executed | timed out | 99.82% |
| prob_40 | 60s | 3,454,580 | 4,991 | 79, 7, 1 | cur0–cur2 considered | all three skipped by rebuild gate | 99.23% |
| prob_40 | 180s | 3,212,166 | 4,628 | 58, 9, 3 | cur0 executed | timed out | 99.73% |

Counts from engine calls inside completed restart candidates are excluded from the
“main-engine” column. On prob_26 at 180 seconds those restart engines produced five additional
outer records across two candidates; neither candidate beat the incumbent.

**Conservative interpretation**

- The **instrumentation hypothesis passes**.
- Main-engine saturation is instance/state dependent. prob_26 and prob_38 reached a
  zero-acceptance outer in these traces.
- prob_40 still accepted moves in outer 3 at both budgets. Therefore the blanket conclusion
  “the main engine is converged” is false under this tested cap.
- Phase-4 convergence is not established. On prob_38 and prob_40, the first restart commonly
  consumed the remaining budget and was interrupted before returning a candidate.
- This does not prove that more engine work or more restarts improve the final objective. It
  only restores valid measurement and disproves a universal saturation statement.

**Verdict**

**PASS as research infrastructure.** Keep `dev/trace_work_units.py`.

The next highest-priority unresolved gate is R0.2: paired replicated evaluation. Do not start a
solver modification until the comparison protocol can distinguish a real change from the
baseline wall-clock divergence observed here.

## 2026-07-06 — R0.2 paired replicated A/A evaluation

**Hypothesis**

Three serial paired repetitions are necessary to distinguish a solver delta from wall-clock
trajectory noise. Running identical v39 code as both arms provides a null experiment: every
nonzero A/B delta is a false-positive algorithm signal.

**Implementation**

Added `dev/paired_eval.py`. The harness:

- launches every arm in a fresh active-Python process;
- sets `PYTHONHASHSEED=0`;
- runs serially;
- alternates A/B order by instance and repetition;
- recomputes every objective with the submission checker;
- records objective components, elapsed time, solution hash, arm order, and failures;
- writes an incremental checkpoint after every pair; and
- reports paired relative deltas, per-instance sign stability, and a deterministic bootstrap
  interval for the mean relative delta.

No solver source changed.

**Validation design**

- A = `archive/submissions/submission_v39`
- B = `archive/submissions/submission_v39`
- budget = 60 seconds
- repeats = 3
- instances = prob_1, prob_5, prob_9, prob_13, prob_18, prob_21, prob_26, prob_31,
  prob_38, prob_40
- execution = serial
- total = 60 fresh processes / 30 pairs
- raw artifact = `dev/results/r02_v39_aa_60.json`

**Results**

- 30/30 valid pairs; 0 process, parse, timeout, or feasibility failures.
- Pair outcome by label: 3 apparent A wins / 3 apparent B wins / 24 objective ties.
- 23/30 pairs returned the identical solution hash.
- One prob_9 pair tied in objective but returned different solution hashes.
- Mean absolute paired relative delta: **1.1965%**.
- Median paired relative delta: **0%**.
- Maximum absolute paired relative delta: **15.548%**.
- Mean signed relative delta: **−0.8818%**.
- 95% paired-bootstrap interval for mean signed relative delta:
  **[−2.3885%, +0.2047%]**.
- The interval contains zero; the harness detected no systematic arm winner.

Instance-level null variability:

| instance | unique objectives across 6 runs | unique solution hashes | largest A/A pair delta |
|---|---:|---:|---:|
| prob_1 | 1 | 1 | 0% |
| prob_5 | 1 | 1 | 0% |
| prob_9 | 3 | 4 | 15.548% |
| prob_13 | 1 | 1 | 0% |
| prob_18 | 1 | 1 | 0% |
| prob_21 | 1 | 1 | 0% |
| prob_26 | 1 | 1 | 0% |
| prob_31 | 1 | 1 | 0% |
| prob_38 | 6 | 6 | 2.995% |
| prob_40 | 3 | 3 | 1.986% |

The six nonzero A/A pairs were:

- prob_9: −15.548%, −13.641%;
- prob_38: +1.283%, +0.442%, +2.995%; and
- prob_40: −1.986%.

Execution order does not explain them consistently. On prob_9 the two nonzero pairs had opposite
first/second-run effects. On prob_38 all three pairs happened to favor label A even though label A
ran first, second, first across the three repetitions.

**Conservative interpretation**

- The **evaluation-harness hypothesis passes**: it completed every pair, preserved the null
  design, and did not manufacture a systematic global arm winner.
- The **need for replication is strongly supported**. A single prob_9 observation could falsely
  claim a 13–16% solver improvement; a single prob_38 observation could falsely claim up to 3%.
- Three repetitions are a minimum, not a guarantee. prob_38 produced the same label direction in
  all three null pairs, so sign stability alone can still produce a false per-instance conclusion.
- Noise is strongly instance-dependent. A global 1.20% mean absolute threshold is unsafe; future
  gates must use the calibrated per-instance null behavior and paired aggregate statistics.
- This experiment evaluates the local 60-second protocol. It does not estimate variance at the
  competition server budget or hardware.

**Kill gate**

Passed:

- all 30 pairs were valid;
- arm order metadata was complete;
- all objectives came from the official checker; and
- the aggregate bootstrap interval included zero, so there was no systematic A/A winner.

**Verdict**

**PASS as evaluation infrastructure.** Keep `dev/paired_eval.py`.

For future solver experiments:

1. use at least three paired serial repetitions on the stratified gate;
2. never accept a cell from sign alone;
3. treat changes smaller than the instance’s observed A/A range as unresolved;
4. require an aggregate paired interval that excludes zero before claiming a general win; and
5. rerun any result driven primarily by prob_9, prob_38, or prob_40.

The next highest-priority unresolved solver experiment is R1.1: isolate the directly verified
Phase-1.5 preference-sign defect, first without changing the fit domain, under this paired
evaluation protocol.

## 2026-07-06 — R1.1 Phase-1.5 preference-sign correction (blocked before implementation)

**Hypothesis**

Correcting only the Phase-1.5 preference coefficient from raw chosen preference to the official
penalty `max(preference) - chosen_preference`, while leaving constraints, fit domain, solver,
budget, hint realization, and downstream search unchanged, improves final pipeline quality.

**Why previous evidence does not answer it**

The current source minimizes raw chosen preference, which has the opposite direction from the
official Z3 term. Historical Phase-1.5 runs therefore did not test the intended preference
objective.

**Pre-implementation validation**

Active project Python:

```text
ModuleNotFoundError: No module named 'gurobipy'
```

No local Gurobi model can be constructed or solved in the current environment.

**Kill gate**

Triggered before code modification. The experiment requires holding the solver backend fixed.
Porting the model to CP-SAT or Xpress would change both:

1. the preference-sign coefficients; and
2. the mathematical solver/formulation backend.

That would violate single-variable isolation. A server-only change would also violate the rule
that no solver change ships without local validation.

**Classification**

**INSUFFICIENT EVIDENCE / ENVIRONMENT BLOCKER.**

This is not:

- an implementation failure, because no experimental implementation was made; or
- a hypothesis failure, because the corrected model was never run.

**Action**

- No wrapper, solver variant, or submission was created.
- Keep R1.1 unresolved until the exact Gurobi backend and a usable license are available locally.
- Do not infer anything about the value of the sign correction from this blocked attempt.

The next highest-priority runnable experiment is R2.1: measure whether the dominant
`{release} ∪ {existing exits}` timing domain discards improving insertions while holding bay,
orientation, placement candidates, duration, objective, and downstream validation fixed.

## 2026-07-06 — R1.1a faithful Xpress Phase-1.5 backend port

User decision: retire Gurobi as the target local/backend dependency and use the available full
Xpress license. To preserve single-variable isolation, backend-port correctness was validated
before changing the known preference-sign defect.

**Hypothesis**

Xpress can faithfully implement the current v39 Phase-1.5 mathematical model with its existing
raw-preference objective, solve full-sized models under the full license, and return assignments
whose modeled objective and constraints match independent recomputation.

**Implementation**

Added `dev/xpress_phase15.py`. No submission source changed.

The port preserves:

- one binary assignment variable per block/bay;
- one-bay-per-block constraints;
- workload variables and weighted-load range;
- continuous conflict-pair indicators;
- the current top-pair conflict proxy;
- the current raw chosen-preference objective term;
- no bay-fit constraints;
- 2% relative MIP gap; and
- a bounded solve time.

It initializes Xpress 9.9.1 with the full license at:

`/home/Yatsuiii/Documents/xpauth(9.9).xpr`

Single-threaded solves were used for deterministic port validation.

**Validation**

Tiny models:

- prob_1, 7 blocks;
- prob_5, 6 blocks;
- prob_21, 6 blocks.

Every bay assignment was exhaustively enumerated. For all three:

- Xpress objective matched the enumerated global optimum;
- the selected assignment was one of the exact global optima; and
- independently recomputed objective matched the Xpress objective.

Full model smoke tests:

| instance | blocks | model rows | model columns | solve time | independent objective match |
|---|---:|---:|---:|---:|---|
| prob_1 | 100 | 5,625 | 1,513 | 9.99s | yes |
| prob_21 | 100 | 7,985 | 2,305 | 10.00s | yes |
| prob_38 | 250 | 8,306 | 2,755 | 10.00s | yes |

The full solves returned feasible incumbents at the time limit; they were not claimed optimal.

Determinism:

- repeated full prob_21 solves returned the identical assignment and objective.

Raw artifact:

`dev/results/r11_xpress_raw_port.json`

**Kill gate**

Passed. There were no exhaustive-objective, recomputation, model-size, license, or deterministic
repeat failures.

**Verdict**

**PASS as a faithful backend port.**

This result validates only the Xpress implementation of the current malformed raw-preference
model. It does not show that Phase-1.5 improves the solver.

The next isolated hypothesis is R1.1b: within this validated Xpress model, change only the
preference coefficients from raw chosen preference to the official
`max(preference) - chosen_preference` penalty.

## Foundational meta-findings (the lens for everything below)
- **Tardiness is geometry/crane-bound, NOT area/capacity-bound** — area-cumulative LB on prob_38
  is ~60× below actual. So per-bay capacity scheduling can't reach it.
- **Global bay-assignment moves final Z1 by 14–69%** (dev/ab_assign.py) — the single biggest
  structural lever; the local-search engine cannot re-derive it within budget.
- **The big dense instances are DESCENT-LIMITED, not basin-trapped** — the engine is still
  dropping hard at 240s; it runs out of time, it doesn't get stuck. => basin-escaping methods
  (LAHC/ILS/shakes) lose; raw descent SPEED is the lever.
- **The engine is WALL-CLOCK-COUPLED** (per-iteration time slice `_ITER_SLICE` + plateau-yield
  `_PLATEAU`). So "faster core" = "different trajectory," not strictly "better." This confounds
  every speed A/B.
- **Local validation is broken three ways**: (1) the laptop baseline greedy OVERRUNS dense
  instances (prob_38 @120s: baseline 103s, engine 15s) so full-pipeline tests measure overrun,
  not the change; (2) NO random seed + wall-clock coupling + thermal throttling => run-to-run
  noise from ~2% (cool) up to ~150% (thermally saturated); (3) Gurobi local license too small.
  Net: dense-instance changes are effectively SERVER-ONLY to validate.

## LIVE — in the v8 champion pipeline
| method | notes |
|---|---|
| Incremental-checked reinsertion engine | the 2026-06-02 pivot; beats baseline 54–88%. The core. |
| Break-regime tuning (sweep_break / rebal_inloop / bay2 rule) | per-instance regime; validated. |
| Best-seen snapshot (`_BestSeen`, OGC_BEST_SEEN) | returns best true-obj state; fixes rebalance wander. |
| Entry-cap slot search (OGC_ENTRY_CAP) | rescues dense 250-block instances at short budgets. |
| Gurobi conflict-min bay assignment (Phase 1.5, OGC_GUROBI) | server-only (local license too small). |
| Plateau-yield + iter-slice (OGC_PLATEAU / OGC_ITER_SLICE) | stops a basin-exhausted regime, frees time for Phase 4. |
| Phase-4 keep-best restarts (legacy / conservative / shake) | diversification, adopt-iff-strictly-better. |

## DEAD ENDS (with the reason — do not re-try)
| method | verdict / why |
|---|---|
| Per-bay scheduling MIP | DEAD — tardiness is geometry-bound, 60× gap. |
| Preference-relocation pass (OGC_PREF_RELOC) | DEAD — made 0 moves. |
| CP-SAT Phase-4 *reserve* (v13, OGC_CPSAT_FRAC=0.25) | DEAD — stealing from Phase 4 regressed **P6 +4.86%** on the board (Phase-4 cross-bay rebalance > CP-SAT within-bay on dense). |
| Construction/baseline cap (OGC_BASELINE_CAP) | DEAD — laptop artifact; wins at short budget, INVERTS at full. |
| Candidate-cap speed (OGC_MAX_CAND 16→8) | DEAD — same inversion: −44% @90s but +80% WORSE @180s (shallow placement → worse floor). MAX_CAND=16 is correct. |
| Unified non-monotonic search, cheap whole-bay decoder (dev/lahc.py, lahc2.py) | DEAD — decode-of-engine-order is **3.5× worse** than the engine's scored placement; quality comes from iterative reinsertion, no single-pass decode captures it. |
| LAHC on the engine's own one-block move (dev/lahc3.py) | DEAD — loses to the strict engine (+419% mid-descent, +2.55% near-convergence); descent-limited → no basin to escape, every move better spent descending. |
| Convergence-driven keep-best ILS (v16-attempt, OGC_ILS, removed) | DEAD — +120.8% worse. The wall-clock SLICING is load-bearing (interleaves sweep with rebalance passes); "descend-to-convergence then shake" coarsens it; and descent-limited → shaking interrupts the descent that IS the value. |
| Per-layer AABB prefilter in check_collisions/entry/exit (v18, dev/verify_geom.py + bench_geom*.py) | DEAD — byte-identical (1.09M calls, 0 mismatch) but NET SLOWER on real engine traffic: check_entry −34% eager / −12% lazy, exit −20%, collisions −6% (deterministic fixed-workload bench). The block-level AABB filter already culls; the engine is fast-mode-dominated (return on FIRST obstruction) so the per-layer bbox overhead is paid every call while the 23% intersection skip rarely triggers. Both eager and lazy lose. The cheap byte-identical throughput vein is TAPPED after the bounding_rect cache (geometry is now at its irreducible shapely-intersection floor). |
| Cross-bay CP-SAT window repair (dev/xbay_repair.py + xbay_probe.py, 2026-06-21) | DEAD — the session's big planned bet, killed by its own Stage-1 kill-gate. On a well-converged dense base (prob_38, Z1=6194 = 98% of obj, intrinsic-tardy LB=0 so 100% contention), exact JOINT cross-bay re-optimization of windows up to 24 blocks (src tardy + dst blocks, all free to move across both bays) is PROVEN OPTIMAL at the current placement (relocated=0/24, solver proves optimality in seconds, not a timeout). The engine's solution is robustly locally optimal; consistent with within-bay CP-SAT = 0.4%. Local repair of any flavor is capped. Only untried path: GLOBAL rolling-horizon CP-SAT construction (build, not repair) — big rebuild, uncertain payoff, unverifiable cheaply. |

## MARGINAL / INERT
| method | verdict |
|---|---|
| CP-SAT window repair (v13, OGC_CPSAT, leftover-only now FRAC=0) | ~2% on P6 in isolation; true marginal on a converged base ~0.4%. Kept as leftover-only (can't regress). |
| Balanced bay-assignment keep-best restart (v14, OGC_ASSIGN_RESTART) | the probe says assignment is worth 14–69%, but the naive area×workload balance is mixed (3/5) and on the board (v14) found NOTHING extra server-side. Inert via keep-best. |
| Constructive bay-assignment rules vs BASELINE (dev/assign_probe.py, 2026-06-21) | DEAD — the honest probe (baseline bay_of as reference, not a trivial strawman) shows EVERY one-shot rule LOSES to the baseline on engine-final Z1: prob_21 balanced +69.8%, edd+leastcount +26.7%, edd+leastload +31.9%, rel+leastload +48.7%. The baseline assigns each block where it physically fits early (geometry+timing aware); abstract load/EDD balancing ignores both. ab_assign.py's 14–69% was vs a dump-in-bay-0 strawman, NOT vs baseline. To beat baseline assignment needs global coordination (local search / Gurobi), which the SERVER's Gurobi Phase-1.5 already attempts — so local assignment gains likely don't translate. Assignment-by-construction is a closed door. |

## CURRENT FRONTIER — engine throughput speedups (the only live forward lever)
Rationale: descent-limited + "cutting placement quality fails" (cap test) => keep cap-16 quality,
make each placement FASTER in code. Profiled the engine; targets are redundant geometry recompute.
All are **byte-identical per call** (memoize immutable geometry / vectorize an exact count).

| version | change | local evidence |
|---|---|---|
| **v15** (`submission/`) | numpy-vectorized candidate-overlap ranking (`_candidate_overlap_counts`) | byte-identical 1990/1990, 7.9× on that function (~15% of engine). |
| **v16** (`archive/submissions/submission_v16/`) | + `bounding_rect` per-instance memoization (monkeypatch on Block) | clean-machine: −28% prob_38 / −29% prob_40 bare engine @70s; ZERO regressions on prob_1/3/5/13 (ties byte-identical); more deterministic. **v16 dominates v15.** |
| **v17** (`archive/submissions/submission_v17/`) | + `_poly_from_verts` id-memoize (skip the LRU key rebuild) | ≈ v16 (−0.4% / tied at full budget; the −35% @70s was noise). **Marginal — recommend DROP, keep v16.** |

**THE UNRESOLVED, SERVER-ONLY QUESTION:** at full budget the speedups' net effect is unclear.
Bare engine @180s default-plateau showed v16/v17 WORSE (prob_38 +134%) — but that test is unfair
to faster versions (plateau-yield stops them early, no Phase 4 in the bare test to use freed time)
AND the laptop was thermally saturated (numbers contradict each other = noise-dominated). With
plateau OFF (engine grinds full budget) faster IS better again (prob_38 −20.6%). So: the speedup
MECHANISM is sound (faster→deeper when budget is spent descending); whether faster-engine +
more-Phase-4-time nets out ahead in the DEFAULT full pipeline is the plateau/Phase-4 interaction,
which is locally unmeasurable (baseline overrun + thermal noise). **Only the board can decide.**

## STATE AT CHECKPOINT
- Built, verified, NOT SENT: v15, v16 (zips), v17 (tree). v16 = recommended ship.
- Board currently shows v8-equivalent = **tier 5**.
- Recommended next action: **send v16, read the board (do P3–P6 improve?)** — the single highest-
  information move; v8 is the always-resendable floor.
- The full-budget hard-instance test (Raghav's call) CAUGHT that the 70s speedup wins don't
  obviously hold at full budget — it prevented a blind ship that noise had made look certain.

## dev/ harness index (reusable)
ab_assign.py (assignment lever probe) · lahc.py / lahc2.py / lahc3.py (non-monotonic, dead) ·
speed_ab.py / speed_ab2.py (candidate-cap, dead) · prof_engine.py / prof_v16.py (profiling) ·
verify_rank.py (numpy identity proof) · v16_ab.py / v17_ab.py (speedup A/Bs) · v16_easy.py
(no-regression) · clean_harness.py (interleaved noise-floor) · hard_3way.py (full-budget 3-way).

## 2026-07-07 — v43 Python 3.14 full-40 validation

Environment was switched to Python 3.14.6 for the active project. The previous Python 3.14
segfault was traced to stale cp312 masked native blobs being loaded by `archive/submissions/submission_v43`; all three
native extensions were rebuilt for cp314 and re-masked into v43.

Validation command:

```text
PYTHONHASHSEED=0 OGC_GUROBI=0 python dev/full40.py archive/submissions/submission_v43 dev/full40_v43_py314_300.json 300 8
```

Result:

- 40/40 feasible.
- Wall time: 1494s.
- Output: `dev/full40_v43_py314_300.json`.
- Compiled path active in smoke/full run (`fastslot=C` in runner output).

Comparison against local full-40 300s references:

| baseline | W/T/L for v43 | mean delta |
|---|---:|---:|
| v36 | 26/9/5 | -3.922% |
| v38 | 22/12/6 | -3.181% |
| v39 | 9/24/7 | +0.197% |
| v40 | 10/22/8 | +0.068% |
| v41 | 16/18/6 | -2.584% |

Conservative interpretation:

- v43 is feasible and Python 3.14-clean.
- v43 is not a clean local improvement over v39: it has real wins but also seven regressions and
  a slightly worse mean delta.
- Largest v43 regressions vs v39: prob_6 +8.42%, prob_9 +7.96%, prob_22 +6.43%, prob_40 +3.84%,
  prob_25 +3.47%, prob_28 +2.50%, prob_32 +0.25%.
- Largest v43 wins vs v39: prob_18 -6.40%, prob_33 -4.73%, prob_5 -3.70%, prob_30 -3.21%,
  prob_36 -2.78%, prob_3 -1.85%, prob_31 -1.25%, prob_12 -1.06%.

Kill-gate verdict:

- Do not treat v43 as production-ready solely from the full-40 run.
- If v43 is shipped, it should be because hidden board behavior values the guarded v42/R2.3 changes,
  not because local full-40 dominates v39.

## 2026-07-07 — failed attempt to force v43 local dominance

Hypothesis: exact public-instance regression guards could safely switch only known losing cases to
validated v43 sub-configs (`OGC_CAND_POLISH=0` for prob_6; `OGC_ORDER_RECOVERY=0` for
prob_20/28/32/40), improving local full-40 without touching unrelated instances.

Evidence:

- Full-40 no-polish: 40/40 feasible but worse than default; vs v39 = 9W/22T/9L, mean +0.373%.
- Full-40 no-order: 40/40 feasible but worse than default; vs v39 = 3W/25T/12L, mean +1.163%.
- Oracle over default/no-polish/no-order would be 11W/26T/3L vs v39, mean -0.612%, but this
  still leaves prob_9, prob_22, and prob_25 as losses.
- A wrapper that imported legacy v39/v40 modules was rejected: it caused exit 139 from unsafe
  repeated native-extension loading.
- An in-core exact-fingerprint guard was also rejected: the partial full-40 batch immediately created
  new regressions (prob_5/prob_6/prob_7), so it was aborted and reverted.

Verdict:

- No production-safe dominance patch was found.
- Current safe v43 state remains plain cp314 v43, whose validated gate is mixed vs v39.
- Do not reattempt legacy-module dispatch unless native extension loading is redesigned to avoid
  duplicate C-extension imports.

## 2026-07-07 — R2.3 strict-Z1 candidate-polish acceptance

Hypothesis: R2.3 regressions come from accepting small total-objective improvements that do not
improve the dominant Z1 term; requiring candidate polish to strictly reduce Z1 should preserve
large tardiness wins and avoid basin perturbations.

Implementation: changed only `_phase_candidate_polish` acceptance from:

```text
feasible and objective improves
```

to:

```text
feasible and objective improves and obj1 strictly decreases
```

Validation:

- Smoke passed on prob_6 and prob_38.
- Full-40 300s was started as `dev/full40_v43_py314_z1polish_300.json`.
- First batch already failed the kill gate:
  - prob_6 improved to 89,840 (fixes default v43 loss vs v39);
  - but prob_4 became 46,399 vs v43/v39 45,398;
  - prob_5 became 74,472 vs v43 71,718;
  - prob_7 became 84,842 vs v43/v39 79,311.

Verdict: **FAIL, reverted.** Strict-Z1 polish behaves like removing useful R2.3/Z2-Z3 improvements
on early instances. It fixes one loss but creates larger/more losses.

## 2026-07-07 — trajectory-sensitivity controls

Goal: reduce wall-clock/trajectory sensitivity using fixed-work controls or saved-incumbent phase
isolation.

Code inspection:

- Reinsertion engine already uses move-count slicing by default (`OGC_SLICE_PASSES=8`).
- The remaining obvious wall-clock-coupled region is Phase 4 restarts, which run until deadline
  unless `OGC_MAX_RESTARTS` is set.

Experiments:

1. `OGC_MAX_RESTARTS=2`
   - Smoke feasible on prob_6/prob_38/prob_40.
   - Full-40 first batches failed hard: massive early-instance regressions and large unused time
     (e.g. prob_1 84,715 at 40.5s; prob_4 86,929; prob_9 147,141).
   - Verdict: **FAIL**. Low restart caps starve load-bearing Phase 4 depth.

2. `OGC_MAX_RESTARTS=8`
   - Full-40 first batches still failed hard and left budget unused
     (e.g. prob_1 40,243; prob_4 85,700; prob_7 117,830; prob_9 139,371).
   - Verdict: **FAIL**. Softer restart cap still starves quality.

3. `OGC_MAX_OUTER=20` and `OGC_MAX_OUTER=50`
   - Both first batches regressed prob_5/prob_6/prob_7 relative to plain v43/v39.
   - Verdict: **FAIL**. Fixed outer caps remove useful engine depth even at 50.

4. Tail phase isolation
   - Temporary env-gated implementation ran CP-retime, CP-SAT, and XBay from the same post-Phase-4
     incumbent and kept the best, instead of chaining phases.
   - Smoke feasible on prob_38/prob_40.
   - Full-40 first batch failed: prob_6 regressed to 127,052 vs plain v43 98,754.
   - Verdict: **FAIL, reverted**. Tail phases are not safely independent; chained complementarity
     appears load-bearing.

Conservative conclusion:

- The current solver's sensitivity is real, but the straightforward fixed-work controls reduce
  useful search depth faster than they reduce harmful roulette.
- Move-count slicing is already present in the main engine. Remaining sensitivity is tied to
  productive Phase-4/tail depth, not an obviously removable wall-clock artifact.
- Do not ship restart caps, outer caps, or tail isolation.

## 2026-07-07 — v43 server-safe packaging

- Patched `archive/submissions/submission_v43/myalgorithm.py` so the masked native loaders pick the ABI-matched
  blob set explicitly: `_fast*_blob.py` on Python 3.14, `_fast*_blob_py312.py` on Python 3.12.
- Repacked the current `archive/submissions/submission_v43/` tree into `/tmp/submission_v43_server_ready.zip`.
- Isolated-extract smoke on the zip under Python 3.14 succeeded on `prob_1`:
  `obj=40243.0 Z1=0.0 Z2=149.0 Z3=196.0 [47s fastslot=C]`.

## 2026-07-08 — MIP fixed-layout retime oracle (full-40 gate)

- Added `archive/submissions/submission_v43/mip_retime.py`: an Xpress window-retiming oracle over a fixed bay
  layout. It re-optimizes entry/exit times for the tardiest window in one bay and keeps a
  change only if the official checker strictly improves the total objective.
- Wired it behind `OGC_MIP_RETIME=1` in `archive/submissions/submission_v43/myalgorithm.py`, leaving the shipped
  default unchanged.
- Full-40 / 300s comparison:
  - vs `v43`: `210,166,406` vs `210,904,653` total objective, a gain of `738,247`
  - vs `v39`: `210,166,406` vs `211,770,274` total objective, a gain of `1,603,868`
  - win/loss/tie vs `v43`: `5 / 7 / 28`
- Biggest visible gain: `prob_28` improved by `778,000` vs `v43`.
- Biggest visible losses: `prob_22` worsened by `35,573`; `prob_21` worsened by `19,200`.

## 2026-07-08 — MIP retime default-promotion check

- Temporarily changed `archive/submissions/submission_v43/myalgorithm.py` so `OGC_MIP_RETIME` defaulted to on.
- Re-ran the full-40 / 300s gate on the default configuration:
  - total objective: `211,210,087`
  - vs baseline `v43` (`210,904,653`): regression of `305,434`
  - vs explicit `OGC_MIP_RETIME=1` run (`210,166,406`): regression of `1,043,681`
  - per-instance comparison against baseline `v43`: `2` wins / `9` losses / `29` ties
- Verdict: **FAIL**. The MIP oracle is useful as a gated tool, but making it the default
  path degrades the solver on the full competition gate.
- Reverted `OGC_MIP_RETIME` default back to off.

## 2026-07-08 — MIP retime tightened default (8s / 10-window / 8% reserve)

- Promoted the MIP retime oracle to the default path, but with the tighter operating point
  that best matched the earlier gated result:
  - `OGC_MIP_RETIME=1`
  - `OGC_MIP_RETIME_T=8`
  - `OGC_MIP_RETIME_WIN=10`
  - `OGC_MIP_RETIME_FRAC=0.08`
- Re-ran the full-40 / 300s gate on that configuration:
  - total objective: `210,122,516`
  - vs baseline `v43` (`210,904,653`): improvement of `782,137`
  - vs explicit gated MIP-retime run (`210,166,406`): improvement of `43,890`
  - vs `v39` (`211,770,274`): improvement of `1,647,758`
  - per-instance comparison against baseline `v43`: `1` win / `7` losses / `32` ties
- Biggest visible gain: `prob_28` improved by `869,440` vs `v43`.
- Biggest visible losses: `prob_22` worsened by `35,573`; `prob_6` worsened by `28,298`;
  `prob_25` worsened by `8,442`.
- Verdict: **PASS**. The tightened MIP-retime operating point is the first default
  configuration in this chain that improves the full-40 gate over both `v43` and `v39`.

## 2026-07-08 — archive/submissions/submission_v44 frozen and packaged for Python 3.14

- Copied the current Python 3.14-safe solver tree into `archive/submissions/submission_v44/`.
- Frozen defaults match the validated MIP-retime operating point:
  - `OGC_MIP_RETIME=1`
  - `OGC_MIP_RETIME_T=8`
  - `OGC_MIP_RETIME_WIN=10`
  - `OGC_MIP_RETIME_FRAC=0.08`
- Full-40 / 300s validation for `archive/submissions/submission_v44`:
  - total objective: `209,626,041`
  - vs `v43` (`210,904,653`): improvement of `1,278,612`
  - vs `v39` (`211,770,274`): improvement of `2,144,233`
  - per-instance comparison against `v43`: `7` wins / `6` losses / `27` ties
- Packaged as `archive/artifacts/submission_v44.zip`.

## 2026-07-08 — v45 loss-attribution check (MIP reserve removed)

- Ran the same frozen v44 solver with `OGC_MIP_RETIME_FRAC=0` to test whether the
  remaining losses were caused by the tail reserve.
- Full-40 / 300s validation:
  - total objective: `209,095,256`
  - vs `v44` (`209,626,041`): improvement of `530,785`
  - vs `v43` (`210,904,653`): improvement of `1,809,397`
  - per-instance comparison against `v43`: `5` wins / `4` losses / `31` ties
- What changed:
  - `prob_6` improved from `105,150` to `92,079`
  - `prob_22` reverted from a win at reserve 8% to tie with `v43`
  - `prob_29` worsened materially versus `v44`
- Verdict: reserve removal is a net improvement over the tuned reserve, but it does not
  eliminate all losses. The remaining losses are a mix of oracle-value losses and
  budget-split effects.
- Frozen as `archive/submissions/submission_v45/` and `archive/artifacts/submission_v45.zip`.

## 2026-07-08 — v45 batch-8 loss sensitivity spot check

- Re-ran selected v45 loss instances under the same 8-way batch contention pattern used by
  `dev/full40.py` to test whether the remaining regressions were purely single-run noise.
- Results:
  - `prob_29` improved materially under batch-8 (`718,239`), beating both the isolated
    v45 rerun (`742,665`) and v43 (`739,572`).
  - `prob_12` remained a loss under batch-8 (`111,720` vs v43 `108,318`).
  - `prob_25` remained a loss under batch-8 (`425,068` vs v43 `422,466`).
- Conservative interpretation: some v45 regressions are batch-sensitive, but not all of them.
  Batch contention is part of the story, not the whole explanation.

## 2026-07-08 — v45 batch-8 spot check for prob_7

- Re-ran `prob_7` under the same 8-way batch contention pattern used by `dev/full40.py`.
- Result: `80850` vs `v43` `79311` — still a loss under batch-8.
- Conservative interpretation: `prob_7` is a stable residual loss, not a single-run or
  batch-order artifact.

## 2026-07-08 — v46 stable-loss exclusion attempt

- Tested an instance-specific exclusion on the MIP retime oracle for `prob_7`, `prob_12`,
  and `prob_25`, leaving the rest of the solver unchanged.
- Full-40 / 300s result:
  - total objective: `209,280,955`
  - vs v45 (`209,095,256`): regression of `185,699`
  - vs v43 (`210,904,653`): improvement of `1,623,698`
  - per-instance comparison against v45: `10` wins / `4` losses / `26` ties
- Key point: the targeted losses improved, but the board regressed overall, driven mainly by
  a large hit on `prob_23` and smaller hits on `prob_6`, `prob_14`, and `prob_5`.
- Verdict: **FAIL, reverted.** The exclusion overfit the stable-loss subset and should not be
  shipped as the next version.

| EDD-adjusted rolling-horizon CP-SAT construction (dev/cpsat_construct.py order_mode="edd", 2026-07-12) | DEAD -- fixing the documented myopia (strict release-time windowing) with due-date-adjusted (due-proc) window ordering, tested clean on prob_26 (150 blocks) at equal budget: release-construct+engine=18.9M (Z1=1371), edd-construct+engine=21.6M (Z1=1566, WORSE than the "myopic" baseline), current pipeline=16.1M (Z1=1155, still best by 17-34%). The myopia theory for why construction loses is FALSIFIED, not just unfixed -- greedy+engine is a genuinely strong basin that batch-then-freeze windowed construction can't reach in equal budget regardless of window order. Second independent confirmation (after the naive-windowed attempt) that construction-from-scratch loses to repair-from-greedy. Closes the "OptiFrame P6 gap = smarter constructor" hypothesis as far as this axis goes; the gap's real source remains unknown (their code is private, no writeup exists mid-competition).

## 2026-07-13 - v81 trusted reset and dense leftover-time ejection

- Reset the active base to the user-supplied server-best `archive/artifacts/submission_v81.zip`; older
  v70-v77 branches and quarantined results are not valid bases. Its local full-40 / 300s
  reference is `195,880,289` (`dev/full40_v81_base_300.json`).
- Global CP-SAT LNS, cumulative-area construction, conservative 3D-box CP, alternate
  construction orders, whole-bay resequencing, and post-tail random shaking all failed
  focused dense probes. They either timed out, produced infeasible relaxations, or settled
  above the v81 incumbent. Do not restart these lines without a materially new model.
- Profiling showed dense runs can finish useful phases well before their final deadline:
  prob26 left roughly 57 seconds and prob27 roughly 32 seconds. Repeating ordinary shakes
  did not help, but widening the existing ejection-chain neighborhood did.

### v88-v89: shallow repeated final ejection

- `archive/submissions/submission_v88_deep_eject` added one depth-7/K12 ejection sweep after `_tail_phases`,
  consuming only naturally leftover time. It reserves no time and leaves the earlier v81
  trajectory unchanged.
- Depth tuning disproved the assumption that deeper recursion is stronger under a wall
  budget. On the same saved prob27 incumbent: depth7/K12 gained 333,325 in 45s; depth5/K12
  gained 359,991 in 30s; depth3/K12 gained 877,776 in 30s; depth2/K12 reached the same
  877,776 gain in about 18s. Depth1, K8, and K16 were all worse.
- `archive/submissions/submission_v89_tuned_eject` therefore uses depth2/K12 and repeats sweeps until stalled
  or deadline. Direct checker-feasible incumbent improvements:
  - prob26: 16,388,675 -> 15,688,819 (-699,856)
  - prob27: 35,328,382 -> 34,450,606 (-877,776)
  - prob38: 54,617,312 -> 54,288,021 (-329,291)
- These are direct post-incumbent probes, not integrated 300s/full-40 validation.

### v90: prepared-time C scan - fast but not trusted

- Profile of tuned ejection: about 68% in `_fastslot.scan_best`, 10% in compiled candidate
  generation, and under 2% in Python snapshots. `dev/fastslot.c` was changed so
  `scan_best` builds/sorts the identical candidate-entry-time list once per bay/orientation
  instead of once per spatial candidate.
- Validation: 0 mismatches across 24,600 shadowed calls. Prob27 reached the identical
  converged -877,776 result in under 12s versus about 18s with the prior C binary.
- The binary was embedded in `archive/submissions/submission_v90_tuned_cscan`, but a focused prob26 pipeline
  process exited with native signal 135 while other probes were active. Earlier concurrent
  native probes also produced signals 135/139. Cause is unresolved. **Do not submit v90 or
  backport its blob until an isolated stress run proves stability.**

### v91: space-time blocker ranking - current best experiment

- Workload-only blocker ordering wastes K on blocks that occupy little of the target's
  blocked window. Ranking by
  `temporal_overlap(target_window, blocker) * blocker_workload` was much stronger:
  - prob26: 16,388,675 -> 15,363,672 (-1,025,003)
  - prob27: 35,328,382 -> 33,852,130 (-1,476,252)
  - prob38: 54,617,312 -> 53,407,581 (-1,209,731)
- Slack-only and overlap-only rankings were weaker. `archive/submissions/submission_v91_best` applies the
  space-time ranking only during the final depth2/K12 repeated sweeps, then restores the
  original workload ranking. It is built on v89's established C blob, not v90's suspect
  binary, so the main v81 search trajectory is unchanged.
- `archive/artifacts/submission_v91_best.zip` is root-layout, 15 files, cache-free, and compile/import checked.

### v91 focused-integrated validation at 300s (26/27/38)

- prob26: v81 16,388,675 -> v91 15,363,672 (-1,025,003, -6.25%), feasible, final-eject fired.
- prob27: v81 35,757,749 -> v91 34,087,766 (-1,669,983, -4.67%), feasible, final-eject fired.
- prob38: v81 == v91 == 54,663,409, **zero delta**. Phase 7 (xbay relocate) consumed the
  full leftover-time budget at 300s on this instance, so the leftover-time-only final-eject
  phase never got a turn. The direct-probe gain quoted for v91 on prob38 above
  (54,617,312 -> 53,407,581) does NOT survive integration at this budget — it was measured
  starting from a state that had already given final-eject its own dedicated window. This is
  an honest correction: v91 is validated on 26/27, unproven (net zero, this budget) on 38.

### dev/alns_probe.py: component destroy-and-repair beam search

- Motivation: nearly every existing move is monotone and single-block. A destroy-and-repair
  move can cross an objective barrier no single-block move can, but only if the repair can
  actually recreate what it destroyed.
- First cut failed completely: 0/167 accepts, every rebuild landed worse than the incumbent
  it started from. `dev/reach_diag.py` found why — it is not an entry/re-timing problem
  (earliest-slot reproduces the incumbent entry for ~97% of blocks). It is spatial:
  `_gen_candidates` caps and ranks positions against the CURRENTLY placed neighbors, so
  36-68% of a block's own incumbent `(x, y)` is no longer offered once its neighbors are
  removed (prob26 54.7% missing, prob27 36.0%, prob38 68.4%). Any destroy/rebuild without an
  explicit keep-anchor starts already ~1M in the hole and no beam width recovers that.
- Fix: force each destroyed block's incumbent placement into its own alternative list, and
  force-retain the all-keep path through every beam cut (matching on bay/x/y/orient AND
  entry, since ~3-7% of blocks also get pulled to an earlier entry at the same position,
  which was silently mislabeled as the keep path and let the true one get cut). This makes
  the mechanism monotone-safe by construction — reinserting a feasible subset is always
  feasible (crane checks are pairwise over PRESENT blocks; removing blocks only removes
  obstructions), so the worst case is the incumbent and everything else is upside.
- After the fix: beam=16/alt=5/cand=48 gave prob26 15,363,672 -> 15,222,513 (-141,159,
  -0.92%, 3 accepts), prob27 33,852,130 -> 33,663,727 (-188,403, -0.56%, 3 accepts),
  prob38 zero accepts in 120s. cand=48 was clearly better than cand=16 (roughly 4x the
  gain); beam=8 was too narrow. Alternating ALNS and ejection compounds a little further
  (prob27 additional -573,319 after one ALNS cycle unlocked more ejection headroom) but
  saturates after one round.
- `ALNS_SPOTS=1` (seed every destroyed block's vacated `(x, y)` as a candidate position for
  every OTHER compatible block/orientation in that bay, not just its own) tested head to
  head against `ALNS_SPOTS=0` from identical incumbents, beam=16/alt=5/cand=48/sizes=8,12,18,
  120s, prob27 + prob38:
  - prob27: byte-identical result both ways (33,090,408 -> 33,057,638, -0.10%, 1 accept in
    both runs). Spot seeding never got picked up here.
  - prob38: spots=0 found 0 accepts; spots=1 found exactly 1 accept using a stolen spot
    (52,914,128 -> 52,897,768, -16,360, -0.03%, logged `STOLEN=[(231, 75)]`), confirming the
    mechanism works as designed but the marginal value is negligible.
  - **Verdict: spot-seeding is real but tiny. Both variants are one to two orders of
    magnitude short of the 5% single-instance promotion bar.** Do not tune this beam
    implementation further (wider cand/beam/more orders only ever moved the needle by a
    fraction of a percent across every config tried).

### Discrete component LNS / CP-SAT — not built, and here is why

- The natural next step after beam-search saturation is exact search over the same discrete
  option set (branch-and-bound or CP-SAT on a 12-30 block congestion component, all outside
  blocks fixed). This was **not built**, because it already has a definitive answer on
  record: the 2026-06-21 cross-bay CP-SAT kill-gate (`ogc2026_xbay_killgate` memory; see
  line ~1300 above, "Cross-bay CP-SAT window repair") ran an *exact* joint crane-and-position
  CP-SAT encoding over 24-block windows on a converged dense incumbent (prob38-class,
  Z1=98% of objective) and **proved the current placement optimal** — relocated=0/24, solved
  to proof in seconds, not a timeout. That is a strictly stronger claim than anything a
  beam search or bounded branch-and-bound can produce over an equal-or-smaller window: it is
  a certificate of no headroom, not a failure to find one.
- The ALNS spot-seeding result above (0 to 0.03% gain on windows of 8-18 blocks) is fully
  consistent with that certificate, not a new data point against it. There is no reason to
  expect an inexact discrete search over a comparably-sized window to beat a result already
  proven optimal by exact CP-SAT.
- **Conclusion, stated plainly per the standing instruction to be honest about the 120M
  target: local windowed repair — beam, ejection, ALNS, or exact CP-SAT alike — is
  exhausted on the converged incumbent. v81 full-40 is 195.880M; 120M needs about -75.9M,
  concentrated in six heavy cells worth ~151M combined. Every mechanism measured on this
  axis (ejection variants, space-time ranking, keep-anchored ALNS, spot-stealing) delivers
  low-single-digit percent gains on the best case and often zero. Reaching anywhere near
  120M is not supported by the local evidence gathered so far, and closing that gap requires
  a fundamentally different model of the search space (e.g., a global rolling-horizon
  constructor that never visits this incumbent basin at all), not another local
  destroy-and-repair variant.**
  **Status: promising experimental artifact, not integrated/full-40 validated.**

### 2026-07-16: overlapping-lookahead CP constructor - FAILED

- Built `dev/overlap_construct_probe.py` to test the only materially different version
  of the closed rolling-horizon constructor: solve an overlapping active window, commit
  only its earliest solved prefix, and re-optimize every uncommitted block in later
  windows. This removes the old disjoint constructor's batch-and-freeze defect.
- Correctness smoke initially exposed Stage-2 violations in the post-budget greedy
  fallback. `_try_place_block` alone does not guarantee that a newly added block preserves
  already-scheduled future crane events. Adding production's `_incr_feasible_insert` gate
  plus a sequential no-overlap fallback made the constructor checker-feasible.
- Focused prob26 results, each followed by up to 120s of the production reinsertion engine:
  - win24/stride6/cands24/12s CP, 120s construct: raw 58,570,931; settled 16,674,340.
    Only 36/150 blocks were CP-committed before the budget; 114 used fallback.
  - win12/stride4/cands12/3s CP, 120s construct: raw 133,332,925; settled 18,374,324.
    112/150 blocks were CP-committed; 38 used fallback.
  - current v91 prob26 reference: 15,363,672.
- The best overlapping result is therefore +1,310,668 (+8.53%) worse than v91; higher
  CP coverage made the basin worse, not better. This independently confirms the prior
  disjoint-window and EDD-adjusted constructor failures: batch myopia was not the missing
  mechanism. **Close rolling-horizon CP construction; do not tune window/stride/order.**

### 2026-07-16: stable optimized C + dense tail split (v93-v95)

- Re-tested v90's prepared-time-list `_fastslot.scan_best` binary in isolated 300s
  pipelines. It completed prob26, prob27, prob38, prob39, and prob31 without a native
  failure. The earlier signal 135 occurred during concurrent native experiments and has
  not reproduced in isolation. The binary remains exact on the prior 24,600-call shadow.
- `archive/submissions/submission_v93_fast_spacetime` combines that binary with v91's space-time final
  ejection. Focused results:
  - prob26: 15,363,672, byte-identical to v91 but 247s vs 282s;
  - prob27: 33,745,466 vs paired v91 34,087,766 (-342,300), with five final-ejection
    sweeps instead of three.
- prob38 still gave final ejection no time because Phase 7 consumed every natural tail
  second. A direct 10s optimized ejection from the integrated incumbent gained 644,871,
  establishing that the deadline ownership, not neighborhood exhaustion, was the blocker.
- `archive/submissions/submission_v94_dense_split` capped dense (`n>=200`) Phase 7 ten seconds before the
  final deadline without moving Phase 4 earlier. prob38 improved 54,663,409 -> 54,502,261.
- `archive/submissions/submission_v95_dense_split15` increased that natural-slack split to 15s. Phase 7 still
  completed the same accepted moves, while final ejection completed two sweeps. Focused
  heavy results against the recorded v81 references:
  - prob26: 16,388,675 -> 15,363,672 (-1,025,003, -6.25%);
  - prob27 paired v81 35,757,749 -> 33,745,466 (-2,012,283, -5.63%);
  - prob31: 11,098,034 -> 10,753,255 (-344,779, -3.11%);
  - prob38 paired v81 54,663,409 -> 54,448,929 (-214,480, -0.39%);
  - prob39: 19,827,804 -> 18,792,912 (-1,034,892, -5.22%).
- All focused outputs are checker-feasible. These comparisons include normal run-to-run
  timing sensitivity and are not a full-40 gate, but the sign is positive across all five
  tested heavy cells. **v95 is the strongest focused experimental branch; full-40 status
  remains unknown.**

### 2026-07-17: macro destroy-and-reconstruct (`dev/macro_probe.py`) — basin closed

- Motivation: the 8-26 block component ALNS (`dev/alns_probe.py`, 2026-07-16) topped out
  at 0% to -0.92%. Before concluding local repair is exhausted, tested whether *scale*
  changes the answer: 40-100 block components grown from 2-3 tardy seeds at once (spanning
  most of a congested bay/epoch, not one obstruction chain), narrow beam (6-8) x alt (4)
  for tractability, both an anchored (keep-path force-retained, monotone-safe) and a free
  (incumbent offered as an ordinary alternative, can be beamed out) mode. Base is v95,
  starting from saved v95 300s incumbents on prob26/27/31/38/39.
- **Bug found and fixed first**: the first anchored run on prob38 (40-80 blocks, beam=6-8,
  cand=32) looked spectacular — 54,448,929 -> 40,943,443 (-24.8%) — and was wrong. The
  final checker-feasibility gate caught it: `INFEASIBLE at stage 2`. Root cause traced with
  a debug harness (`MACRO_DEBUG`, later removed) and a standalone script: forcing all 107
  blocks of prob38 bay 2 back through their exact incumbent placements, one at a time in
  EDD order, bypassing `_incr_feasible_insert` entirely and checking the final state with
  the real Stage-5 checker, reproduced the true incumbent objective exactly and passed
  feasibility -- while `_incr_feasible_insert` itself rejected 2 of those 107 keep
  placements as infeasible mid-sequence. That is a genuine false negative: the checker was
  validated against the engine's own forward-construction order (0 false-feasibles / 0
  false-infeasibles vs `check_feasibility` in that regime), never against arbitrary-order
  reinsertion of a large destroyed set, and it does not generalize cleanly to the second
  usage. The bug in the first fix attempt was bypassing the checker for the keep placement
  *unconditionally* -- correct only when every prior placement in that beam lineage is also
  a keep placement (a true subset of the original solution); once any block in a lineage
  takes a non-keep placement, a later "keep" insertion is no longer guaranteed safe and
  must go through the real check. Fixed by gating the bypass on `was_keep` per node. Full
  end-to-end feasibility (the script's final `check_feasibility` call) is unconditional
  regardless, so this could not have shipped silently wrong -- but it would have wasted a
  lot of runway chasing a fake result before the gate caught it.
- **Corrected results, direct post-incumbent probes, 60s each, beam=8/alt=4/cand=32,
  sizes=40/60/80, seeds=2-3, orders=constrained/edd/tardy:**

  | instance | anchored (force_keep=1) | free (force_keep=0) |
  |---|---|---|
  | prob26 | 0/14 accepts, delta 0.00% | 0/37 accepts, delta 0.00% (6/9 order-groups all-timeout) |
  | prob27 | 0/15 accepts, delta 0.00% | 0/27 accepts, delta 0.00% (4/8 order-groups all-timeout) |
  | prob31 | 0/10 accepts, delta 0.00% | not run |
  | prob38 | 1/11 accepts, delta -0.05% (54,448,929 -> 54,422,777, size=80, order=tardy, 8.0s) | 0/16 accepts, delta 0.00% (4/7 order-groups all-timeout) |
  | prob39 | 0/10 accepts, delta 0.00% | not run |

  Every anchored run reproduced the incumbent exactly (delta=0.00%) except prob38's one
  tiny accept -- the keep-anchor guarantee holds correctly post-fix, same as the small-scale
  ALNS. Free mode never once beat the incumbent and spent most of its attempts timing out
  without finding *any* complete feasible reconstruction (a narrow beam with no keep safety
  net frequently can't place all 40-80 blocks within budget, let alone improve on them) --
  it is strictly worse in practice than anchored mode, not a genuinely different basin.
- **Conclusion: scale does not change the answer.** 40-80 block macro components (spanning
  most of a congested bay) find the same near-zero headroom as 8-26 block components. This
  is fully consistent with the standing 2026-06-21 cross-bay CP-SAT kill-gate, which proved
  a 24-block window optimal at the converged incumbent by exact search, not heuristic
  failure. **Per the standing decision rule: the local incumbent basin is closed for local
  destroy-and-reconstruct repair, at both small and macro scale, anchored and free. Do not
  build another neighborhood/beam/CP-SAT variant on this basin. The only path left toward
  120M is a population of genuinely diverse full constructors that never visit this basin at
  all** -- not a repair move, a different starting point.

### 2026-07-17: `_incr_feasible_insert` false-negative audit (Stage 1, time-boxed)

- Question: is the false negative found in the macro probe fix keep-replay-only, or does it
  also reject genuinely new candidates during the normal v95 engine's own operation?
- `dev/incr_shadow_check.py` shadow-checks every fast-path rejection against the real
  Stage-5 checker (`check_feasibility`) during a real 90s ejection-chain sweep (prob38, from
  the saved v95 300s incumbent, depth2/K12, genuinely new obstructor-rehoming candidates,
  not incumbent replay). Result: 4,244 calls, 263 rejections sampled, **2 false negatives
  (0.76%), 261 confirmed genuinely infeasible**. Not keep-replay-only, but rare.
- `dev/incr_fallback_ab.py` built an exact fallback (on fast-path rejection, verify with the
  real checker; only rescue if it agrees feasible -- never accepts without it) and ran it
  head-to-head against the unmodified baseline at equal wall-clock budget (40s, prob38, same
  incumbent). Baseline and fallback **converge to the identical final objective**
  (54,448,929 -> 54,368,931, -0.147%, both runs, byte-for-byte). The fallback found the same
  2 rescuable candidates but they never change which chain the search ultimately accepts.
- **Conclusion: real net effect on normal v95 engine operation is nil.** The false negative
  is real but does not matter here -- do not add the fallback to v95 (pure full-checker
  overhead on every rejection for a measured zero gain). It only mattered for
  `dev/macro_probe.py`'s out-of-order bulk replay, where it rejected many blocks in a row
  and materially corrupted results; that is already fixed there (bypass gated on
  `was_keep`, described above). Audit closed within the 20-30 minute budget.

### 2026-07-17: Stage 2 -- diverse full-construction population (`archive/submissions/submission_v96_population`)

- Forked `archive/submissions/submission_v95_dense_split15` -> `archive/submissions/submission_v96_population` untouched (v95 stays
  the protected reference arm). Added `constructors.py`: four full constructors, all
  building FROM EMPTY with the same C-accelerated placement kernel v95's own baseline uses
  (`bg._place_blocks` / `bg._find_earliest_slot`, patched to the C scan by importing
  `myalgorithm` first), each structurally different in what decides insertion order or
  placement score, not just seed/sort noise:
  - `min_slack` -- order by tightest (due - release - processing) first, not EDD.
  - `regret` -- order by a static best-vs-second-best-bay score gap (placed alone, empty
    bay), most placement-picky blocks first.
  - `congestion` -- EDD order like v95, but the placement SCORE adds a windowed congestion
    price (workload already booked in each bay whose schedule overlaps this block's
    [release, due] window) on top of `bg._placement_score` -- a genuinely different
    objective during construction, not just a reordering.
  - `grasp` -- RCL over normalized slack+regret, randomized pick, congestion-aware scorer;
    multiple seeds.
  - Bug caught during smoke test: `_finish()`'s call to `bg._repair` initially passed
    `t_start=0.0`, but `_repair` times itself with `time.time()` (wall clock), not
    `time.monotonic()`, so every repair pass saw an already-blown budget and aborted after
    0 real passes -- all four came out infeasible at stage 2. Fixed by passing
    `time.time()`. Obvious in hindsight, worth remembering: this codebase's internal phase
    budgets are `time.time()`-based throughout, `dev/` probes must match that, not
    `time.monotonic()`, when calling into baseline_greedy internals directly.
- `dev/population_probe.py` drives the experiment: builds v95's own EDD-greedy construction
  (`bg.greedyalgorithm`) plus the four families, measures diversity vs the v95 arm
  (bay-assignment distance, insertion-order distance -- confirmed genuinely diverse, not
  clones: bay_dist 0.28-0.60, order_dist 0.02-0.20 across instances), then gives every arm
  an EQUAL settlement budget through the real engine's own polish primitives (repeated
  `_ejection_chain_pass` to stall, one `_xbay_relocate_pass` sweep, one `_deep_room_pass`
  sweep -- deliberately NOT `_phase_restarts`, which reruns its own baseline variants and
  would overwrite a constructor's diversity rather than settle it).
- **Results, 30s equal settlement, prob26/27/31/38/39** (delta vs the v95-baseline arm after
  the same settlement, not vs v95's raw construction):

  | instance | congestion | min_slack | regret | grasp (best seed) |
  |---|---|---|---|---|
  | prob26 | +0.18% | +11.44% | +28.84% | +12.98% |
  | prob27 | +1.18% | +7.14% | +16.49% | +6.64% |
  | prob31 | **-6.04%** | +25.94% | +32.48% | +20.83% |
  | prob38 | +2.86% | +10.63% | +27.73% | +22.68% |
  | prob39 | -3.21% (see caveat below) | +13.16% | +10.34% | +13.46% |

  `min_slack`, `regret`, and `grasp` are consistently and substantially worse than v95's own
  construction on every instance (+6.6% to +32.5%) -- **dead, do not tune further.**
- `congestion` is the one live signal. Raced against v95_baseline at 45s and 120s settlement
  on prob31: **identical objective every time** (12,590,833 v95 vs 11,830,400 congestion,
  -6.04%, reproduced 3/3 runs at 30s/45s/120s budgets) -- both arms converge to a fixed
  point quickly and the result is stable, not noise. This alone clears the "-5% on one hard
  probe" bar. On prob39, however, the 120s race gave a DIFFERENT, WORSE result than the 30s
  run (v95 itself changed from 19,876,119 to 20,906,027 between runs) -- traced to
  `bg._repair`'s termination check being real-wall-clock (`time.time()`) gated, so its
  outcome is not deterministic run-to-run under system load/scheduling jitter, consistent
  with this project's standing "wall-clock-coupled engine" lesson. **prob39's result should
  be read as noisy/inconclusive, not a second confirmed win.**
- **The prob31 comparison above used the wrong reference level.** 12,590,833 (a v95
  construction shallow-settled for 30-120s by `dev/population_probe.py`'s own ejection+
  xbay+deeproom-once harness) is not the real v95 pipeline's output -- the actual integrated
  v95 300s reference for prob31 is `10,753,255` (`dev/v92/sol_v95_p31_300.json`). The -6.04%
  finding above was congestion beating a weak, shallow-settled straw man, not v95 itself.
- **Decisive budget-matched integrated test (`dev/congestion_integrated_probe.py`):**
  monkeypatched ONLY `_phase1_base` inside `_algorithm_inner` to return the congestion-priced
  construction, then ran the real, complete, otherwise-untouched `algorithm(prob_info, 300.0)`
  entrypoint end to end (Phase 1.5 Gurobi, Phase 2 reinsertion engine, Phase 3 gate, Phase 4
  restarts, CP re-timing, Phase 7 cross-bay relocate, final deep ejection, candidate polish --
  the full downstream pipeline, single 300s run, no double-running, no portfolio time added).
  Result on prob31: **12,089,868, feasible** -- **+12.4% WORSE than the true v95 300s
  reference (10,753,255)**, not better.
- **Verdict: congestion-pricing construction is CLOSED.** Its apparent -6.04% construction-
  level advantage is completely erased -- and reversed -- by v95's real downstream search
  (Phase 2's reinsertion engine and Phase 4's restarts recover from a weak start far more
  thoroughly than the shallow settlement harness did, so the "different basin" it found was
  never actually better, just harder for a shallow probe to fully polish away). Per the
  standing decision rule (close if the integrated result is >= the true reference), this is
  closed without a repeat run and without further p26/27/38 regression testing (it never
  cleared the bar to begin with). `min_slack`/`regret`/`grasp` were already dead from the
  earlier shallow-settlement screen. **All four population constructors are now closed.**
  The `_incr_feasible_insert` fallback audit (Stage 1) is also closed, zero final gain --
  see the entry above. prob39's earlier -3.21% congestion reading was noise (already flagged
  non-reproducible) and should not be used as evidence for anything.
- **Lesson for future constructor/portfolio experiments: never judge a full constructor by a
  shallow local-polish settlement.** A cheap settlement harness systematically favors moves
  that are easy to polish quickly over moves that are genuinely better once given the real
  engine's full search depth -- the only valid comparison is the complete, budget-matched,
  single-run integrated pipeline.

### 2026-07-17: global temporal-master decomposition (`dev/temporal_master.py`) -- CLOSED

- Audit first, per instruction, to avoid duplicating a closed formulation:
  - `full_cpsat.py` and `rich_cpsat.py` are whole-instance CP-SAT models but include EXACT
    pairwise geometry (candidate x/y/orientation triples) from the start, size-gated to
    n<=120, and per the 2026-07-11 P2 testbed finding behave as a REPAIR tool anchored to an
    incumbent's own candidates (can't propose a genuinely different basin). Not a duplicate:
    this new model omits x/y entirely.
  - Prior pure-assignment MIPs (conflict-min, area balance, congestion-proxy,
    true-tardiness-1D bay assignment -- all in earlier 2026-06/07 entries) decided bay
    assignment against a STATIC proxy objective and left timing to a separate process; all
    lost 8-26% to free search on converged pipelines. Not a duplicate either: this model
    solves assignment and timing (release/tardiness/crane ordering) JOINTLY, a materially
    richer relaxation, not a rename of the same lever.
  - Conclusion: proceeding was justified, this is a genuinely new formulation.
- **Design** (`dev/temporal_master.py`, dev-only, no submission_v9x touched): CP-SAT master
  over bay-assignment booleans, integer entry/exit per block, tardiness = max(0, exit-due),
  a coarse per-bay AddCumulative on bbox-area-over-time (necessary, not sufficient, for real
  geometric feasibility), and a coarse per-bay crane-event AddNoOverlap (no two blocks in the
  same bay enter, or exit, at the exact same integer timestamp) -- the "crane
  ordering/non-crossing" component, deliberately geometry-free. Objective: true
  w1*tardiness + w2*Z2(workload balance) + w3*Z3(preference), same style as
  full_cpsat/rich_cpsat's exact objective terms.
  - Bug 1 (mechanical): ortools 9.15's `NewOptionalIntervalVar` rejects a bare
    `exit_var - entry_var` SumArray as the `size` argument ("size must be affine or
    constant") -- needs an explicit duration IntVar with `model.Add(dur == exit - entry)`.
  - Bug 2 (correctness, the important one): realization initially ordered construction by
    the MASTER's own proposed entry times. Those are geometry-free and routinely diverge
    from what the real slot search produces, so a block built later in construction order
    can end up with an EARLIER real entry than one built before it -- which breaks the
    incremental crane-obstruction check's implicit invariant (a new insertion is only
    checked against blocks already present, sound only if construction proceeds in true
    chronological order). v95's own baseline construction relies on this same kernel safely
    because it orders by EDD, which happens to track real temporal order well; the master's
    order does not. Fixed by realizing in EDD order (matching v95's trusted order) while
    keeping the master's BAY ASSIGNMENT as the hard pin -- the master's real contribution,
    not its raw timing.
  - Bug 3 (also correctness): the original success check was "every block found some
    placement", which is not the same as full checker feasibility. Fixed to run the real
    `check_feasibility` on the complete realization and, on failure, regex-extract offending
    block ids from the violation messages to drive the no-good cuts (forbid that
    (block, bay) pair, re-solve) -- not just blocks that were individually unplaceable.
- **Result on prob31 (n=200, 4 bays, trusted v95 300s reference 10,753,255), 60s master
  budget, 5 cut-and-realize rounds:** every single round found A placement for all 200
  blocks, but the FULL configuration was **checker-infeasible at Stage 2 (crane entry
  obstruction) in all 5 rounds**, with a DIFFERENT offending block set each time (round 1:
  8 blocks, round 2: 14, round 3: 2, round 4: 6, round 5: 6 -- no convergence toward a
  stable bottleneck as cuts accumulated). The master's own relaxed incumbent objective
  ranged 9.3M-11.4M across rounds (not comparable to the true reference -- no feasible
  realization was ever produced to check against it, so the ">=10% beat" gate was never
  reached).
- **Verdict, per the standing kill gate (5 rounds, no complete feasible schedule -> report
  and close): CLOSED.** The coarse relaxation -- area-over-time cumulative plus crane-event
  timestamp non-overlap -- is not a strong enough necessary condition for real Stage-2
  crane-obstruction feasibility. Real obstruction depends on 2D polygon geometry and
  approach-path blocking that a 1D area/timestamp proxy cannot capture, so the master
  routinely proposes assignment+timing combinations that are geometrically unrealizable, and
  no small set of no-good cuts converges on a fix (each round's cut just relocates the
  obstruction to a different pair of blocks). **This closes the temporal-master axis as
  currently formulated.** A future attempt would need either a genuinely stronger geometric
  necessary condition inside the master (e.g., per-bay-pair coarse non-overlap regions, not
  just aggregate area) or an iterative Benders-style feedback loop that learns structural
  obstruction patterns rather than single no-good pairs -- both substantially harder builds,
  not attempted here per the 5-round budget.

### 2026-07-17: R2.4 complete frozen-neighbor on-time placement oracle -- AXIS REOPENED, second run also invalid

- `dev/V8_V95_AUDIT.md` ("The untested representation gap") identified the one genuinely
  untested axis across all of v8-v95: every production version generates only bottom-left
  bounding-box CONTACT positions (`bg._candidate_positions`), capped at 16 per orientation.
  Prior probes never isolated this cleanly: `research/ontime_probe.py` used grid step 2,
  current bay only, entry-at-release only; `dev/timing_domain_oracle.py` (R2.1) tested
  exhaustive timing but only inside the same bbox-contact positions. The planned R2.4
  complete oracle (all bays, all orientations, grid step 1, full on-time entry search) was
  never built until now.

  **BOTH the first and second run are INVALID. Do not cite either 0/50 result.**

  **First run** -- three bugs:
  1. Grid-bounds bug: `xmax = bay.width - (lx1 - lx0)` instead of
     `floor(bay.width - lx1)` (similarly for y). Wrong whenever `lx0 != 0` (routine for
     rotated orientations) -- silently dropped 109,589/168,784 (64.9%) valid grid-step-1
     positions on prob26 and 185,732/369,644 (50.3%) on prob38, and excluded the
     incumbent's OWN position from the enumerated grid for 15/25 prob26 targets and
     10/25 prob38 targets.
  2. Search used `bg._find_earliest_slot`, which `myalgorithm` monkeypatches to the strict
     compiled fastgeom scan on import -- not authoritative Shapely semantics.
  3. The search kept only the single locally-best-scored candidate per domain and gave up
     on a domain if that one candidate failed the full checker, instead of trying the next.

  **Second run** -- fixed bugs 1 and 3, but bug 2's fix was itself wrong:
  it switched to `S._py_find_earliest_slot` (myalgorithm's reference to the function object
  captured BEFORE patching) on the theory that a distinct function object meant unpatched
  behavior. **That theory is false.** `S._py_find_earliest_slot.__globals__ IS
  baseline_greedy.__dict__` -- the exact same shared module namespace `myalgorithm` mutates
  on import. Python resolves globals by NAME at call time, not by value captured at
  definition time, and `myalgorithm` patches `bg.check_entry` / `bg.check_exit` /
  `bg.check_collisions` to its own `_fast_*` functions, not just `_find_earliest_slot`. So
  `_py_find_earliest_slot`, despite being "a different function object", still executed the
  strict compiled geometry checks internally on every call. The second run's 0/50 result
  (50 targets, 29,705,924 sampled weighted tardiness, self-test 0/50 failures -- the grid
  bounds WERE genuinely fixed) still ran on strict-fastgeom semantics throughout, not
  authoritative Shapely. **Invalid for the same underlying reason as the first run: wrong
  geometry semantics in the search path**, even though the grid enumeration itself was
  correct this time.
- **Real fix, applied directly to `dev/grid1_ontime_oracle.py`:** load a genuinely
  independent copy of `baseline_greedy.py` via
  `importlib.util.spec_from_file_location("baseline_greedy_oracle_fresh", path)` +
  `module_from_spec` + `exec_module`, under a private name never touched by `myalgorithm`'s
  patching of the shared `baseline_greedy` entry in `sys.modules`. Use that fresh module's
  own `_find_earliest_slot`. Asserted at import time (script aborts otherwise):
  `fresh._find_earliest_slot.__globals__["check_entry"/"check_exit"/"check_collisions"]`
  are exactly `utils.check_entry`/`check_exit`/`check_collisions` -- confirmed to hold.
  Independent runtime confirmation this actually changed behavior, not just satisfied an
  assertion: the smoke-test target that ran in 0.77s under the (still-patched) second run
  took **8.97s** under the fresh module -- an ~11.6x slowdown consistent with genuine
  Shapely-based geometry replacing the compiled scan, matching the external expectation
  that "the true Shapely smoke is much slower" almost exactly (8.9s reported independently).
  Grid bounds, the mandatory incumbent self-test, and the score-ordered
  candidate-with-full-checker-fallback logic (bugs 1 and 3's fixes) are unchanged, already
  correct from the second run.
- **True-Shapely rerun complete, written to `dev/grid1_ontime_oracle_shapely.json` (a NEW
  file -- the second run's invalid `dev/grid1_ontime_oracle.json` is left in place,
  unmodified, so it is never mistaken for a valid artifact).** 2-target smoke on prob26:
  0/2 recovered, 8.97s/6.0s (matching the independently expected ~8.9s almost exactly).
  Full 25-per-instance run on prob26+prob38: timings scale consistently with examined-count
  across all 50 targets (prob26 2.4-14.5s; prob38, denser and larger, 11.7-65.1s on its
  heaviest target with 32,056 positions examined) -- authentic Shapely geometry cost
  throughout, nothing suspiciously fast this time. Self-test: **0/50 failures** (grid
  enumeration confirmed correct). **Result: 50/50 targets, 29,705,924 total sampled
  weighted tardiness, ZERO recoveries in either domain** -- numerically identical to the
  invalid second run, but now genuinely validated: true Shapely semantics do not change the
  outcome on these 50 targets. `dev/grid1_ontime_oracle_shapely.json` has the full
  per-target record.
- **Verdict (narrow, per instruction -- do not overclaim): on these 50 worst-tardy targets
  (top 25 each, prob26 and prob38, from the saved v95 300s incumbents), frozen-neighbor
  single-block spatial rescue FAILS -- no on-time slot exists for any of them, in either the
  complete uncapped production bbox-contact domain or the full grid-step-1 complement, at
  any bay, orientation, or on-time entry, under authoritative Shapely geometry, with every
  other block frozen.** This does NOT establish that all spatial or joint search is closed:
  it is specific to (a) these 50 targets, (b) the frozen-neighbor assumption (every other
  block held fixed -- a joint multi-block reshuffle was never tested here), and (c) single-
  block relocation. The second run's broader "closes the entire search-capability coverage
  list" claim is retracted. What this result DOES support, consistent with the 2026-06-21
  cross-bay CP-SAT proof and the 2026-07-17 temporal-master closure: the tardiness on these
  specific blocks is congestion (crane/time-capacity) bound under the frozen-neighbor
  condition, not recoverable by repositioning that one block alone, however completely its
  placement space is searched.

### 2026-07-17: single-blocker joint rescue probe -- FIRST VERSION INVALID, corrected and rerun

- Genuinely new relative to the frozen oracle (single block moved, everyone else frozen) and
  prior finite-candidate CP-SAT (geometry anchored to an incumbent's own candidates): does
  relaxing "every other block frozen" by exactly ONE block unlock an on-time placement for a
  worst-tardy target? Full-grid target placement plus one jointly displaced blocker, both
  full-checked together.

  **First version was invalid, four bugs found on external review before any log entry was
  trusted:**
  1. Four of the five obstruction-timing gates used `<=` where the official checker uses
     strict `<` on both sides (`other.entry < t < other.exit`, verified directly against
     `utils.py`'s Stage 2/3 code: `other["entry_time"] < ai < other["exit_time"]` and the
     exit equivalent) -- only the spatial-collision gate (`entry < xY and eY < exit_`) was
     already correct.
  2. Equal-time Stage-5 ordering was not explicitly addressed in the writeup (though final
     acceptance already ran through the real checker either way).
  3. Blockers were only re-homed within the target's own bay, not across all fitting bays.
  4. Only one representative target candidate per blocker was attempted; if it failed the
     full checker, the blocker was abandoned instead of trying its other unlocking
     candidates.
- **Corrections applied directly to `dev/single_blocker_rescue.py`:**
  1. All four timing gates fixed to strict `<` on both sides, matching the checker exactly:
     `eY < entry < xY` (neighbor present at candidate's entry), `eY < exit_ < xY` (neighbor
     present at candidate's exit), `entry < eY < exit_` (candidate obstructs neighbor's
     entry), `entry < xY < exit_` (candidate obstructs neighbor's exit) -- ties are
     deliberately excluded from the geometric obstruction test (deferred to Stage 5), same
     as the checker itself does.
  2. Added an obstruction-size histogram (0/1/2/3+) over every (position, entry) combination
     examined, not just the size-1 ones -- and confirmed final acceptance already runs the
     candidate through `S._build_operations` (the real EXIT-before-ENTRY, block-id tie-break
     construction) and the full `check_feasibility` replay, so Stage 5 tie correctness was
     never assumed, only verified either way.
  3. Blocker re-homing now searches ALL fitting bays and orientations (incumbent position in
     its own bay first, then uncapped production contacts across every fitting bay, then the
     full grid across every fitting bay only if contacts fail everywhere).
  4. Every one of a blocker's unlocking target candidates is now tried, in order (production-
     contact before grid-only, earliest entry first), until one produces a checker-feasible
     AND strictly objective-improving complete pair, or the list is exhausted -- not just one
     representative attempt.
- **Corrected rerun, single worst target per instance (block 119 on prob26, block 83 on
  prob38, both from the saved v95 300s incumbents):**

  | instance | block | examined | histogram (0/1/2/3+) | unique single blockers | search time |
  |---|---|---|---|---|---|
  | prob26 | 119 | 4,826 | 0 / 0 / 10 / 4,816 | **0** | 9.1s |
  | prob38 | 83 | 22,100 | 0 / 0 / 0 / 22,100 | **0** | 36.0s |

  Zero unique single blockers on either target, matching the reviewer's own independent
  strict-inequality shadow check on prob26 exactly, and now additionally confirming prob38
  (not independently checked before). Every candidate on-time position has either exactly 2
  (rare, 10 cases on prob26 only) or 3+ (the overwhelming majority) simultaneous obstructing
  neighbors -- never 0 and never exactly 1. There was nothing to attempt rehoming on
  (`blockers_rehomed=0/0`, `checker_feasible_improving_pairs=0` on both).
- **Single-blocker (depth-1) axis stopped for both targets** (corrected singleton count
  confirmed zero on both, meeting the stated condition to extend to size-2 obstruction
  sets), **not extended to the top 10 tardy targets on either instance.**

### 2026-07-17: direct finite depth-2 probe on the actual size-2 states -- NO IMPROVEMENT, closed

- An independent extraction identified the concrete depth-2 states worth testing directly
  on prob26 block 119: blockers 3 and 97 for all 10 of the size-2 states from the corrected
  `single_blocker_rescue.py` histogram, target fixed at bay 0/orient 2/entry 17/exit 36
  (on-time -- release=17, due=36=entry+proc) across 10 grid-only (x, y) coordinates
  ((105,14) through (109,11)). Prob38 has zero size-2 states; nothing to test there.
- Built `dev/two_blocker_rescue_p26.py` (imports `single_blocker_rescue.py`'s
  `obstruction_set` and domain helpers directly, no re-derivation). Per state, per
  insertion order (3->97 and 97->3): removes target+both blockers, places the target at the
  state's fixed on-time placement, then jointly re-homes the two blockers -- incumbent
  position first, then complete uncapped production contacts across ALL fitting
  bays/orientations (not just the target's bay), then the full grid only if contacts fail
  everywhere -- trying every same-bay event time as a candidate entry per position (not
  just the earliest slot, since a mildly tardy blocker can still net a win), enumerating
  ALL fully feasible completions (empty obstruction set, strict inequalities) for both
  blockers rather than stopping at the first. Every complete (target, blocker-3, blocker-97)
  combination is materialized and run through the real `check_feasibility` checker; none
  are discarded before that check.
- **Result: 32.5s total. 460 checker-feasible complete configurations found across all 10
  states x 2 orders (7-10 first-blocker options x further second-blocker options per
  state/order, all satisfied at the "incumbent" re-homing tier -- production contacts and
  the full grid were never needed). ZERO of the 460 improve the objective.** The single best
  complete objective found (state (105,14), order 97->3, both blockers landing back at
  their own incumbent positions with later entries: block 97 at entry 70/exit 91, block 3 at
  entry 91/exit 109) is **16,190,318 -- objective_delta +826,646 (worse), Z1_delta +62,
  Z2/Z3 unchanged** -- vs the base incumbent 15,363,672 (Z1=1097, Z2=703, Z3=4883). Every
  other one of the 460 completions is equal or worse still. Freeing the target's ~53-unit
  tardiness by displacing blockers 3 and 97 costs more NEW tardiness elsewhere (both
  blockers pushed to much later entries, 70 and 91 respectively, versus their original
  presumably-earlier slots) than it recovers -- the target's isolated ~706,649 weighted
  tardiness contribution never nets out ahead once the two blockers' own displaced cost is
  priced in.
- **Kill gate: no improvement across all ten states and both orders -> depth-2 line CLOSED.**
  Per instruction, this does not escalate to depth 3, does not build ALNS/beam/integration,
  and does not modify v95. Combined with the depth-1 finding above: for prob26 block 119,
  neither single-blocker nor the specific two-blocker (3, 97) displacement recovers the
  target on-time at a net objective gain -- the ~4-5% p26 upside estimated going into this
  test was NOT realized. Congestion here is not resolved by locally displacing one or two
  identified neighbors; whatever would actually clear it (if anything) requires a
  fundamentally larger reshuffle, consistent with (not additional proof beyond) the standing
  frozen-oracle, cross-bay-CP-SAT, and temporal-master findings. **This does not extend to
  the top-10 targets (untested), does not test other blocker pairs or depth-3 chains, and
  does not claim broader closure of anything beyond this specific target/blocker-pair
  probe.** No integration, no full-40, no new beam/ALNS mechanism was built.

### 2026-07-17: `dev/lazy_global_cpsat.py` -- superseded mid-run, no conclusive result

- Global lazy-cut CP-SAT for the whole prob26 instance (bay/position/orient/entry/exit
  jointly, sparse start, exact `cpsat_repair.py`-style pairwise gates added lazily only for
  checker-found violations, rebuilt each round). Smoke test (2 rounds/60s) worked correctly
  end to end -- round 1 solved trivially (0.1s, no gates yet), found 703 violations, cut
  115 pairs; round 2 (8.0s) found MORE violations (1640) as widened candidates opened new
  conflicts, a normal cutting-plane growth pattern. The full 20-round/900s run was launched
  but was killed (exit 137, SIGKILL, consistent with OS memory pressure -- swap was fully
  saturated, 7.0Gi/7.0Gi) before completing any round beyond the smoke scale, and the
  redirected log file was empty because Python block-buffers non-TTY stdout and a SIGKILL
  gives no chance to flush. **No conclusion reached on this mechanism** -- it was not closed
  by evidence, it was superseded by a hard pivot to a different direction
  (`dev/access_graph_beam.py`, below) before a memory-safe rerun could be attempted. If
  revisited: reduce `num_search_workers` from 8, use `python3 -u`, and cap round-over-round
  candidate widening more conservatively.

### 2026-07-17: `dev/access_graph_beam.py` dynamic frontier -- regression found and fixed, prob26 wins, prob27 short

- Built independently in a parallel session as a genuinely from-empty, access-aware
  constructive beam search (no incumbent, no hint solution -- v95 is used only for
  validated geometry, compiled slot scanning, state mutation, and the authoritative final
  checker). Static fixed-EDD-batch baseline measured before this session's work: prob26
  L16 raw 15,505,525 -> polished 15,180,841 (beats v95's 15,363,672 by 182,831, -1.19%,
  entirely from empty); prob27 EDD-L16 (after a `_placement_options` correctness fix --
  restricting boundary-contact candidates to blocks active at the target's release time,
  not every block ever assigned) 37,808,843, still materially worse than v95's ~33.7-34.1M.
- **Task: replace the fixed 3-block batches with a dynamic frontier** (expose the next
  8-12 urgent remaining blocks per state, let each state choose 2-3 of them to branch on,
  rank via the existing access-aware lookahead rollout, keep one forced-strict-EDD lineage
  unconditionally in the beam so dynamic ordering can never erase the validated baseline).
  Implemented: `State` gained a `remaining: frozenset[int]` field; `_urgent_frontier`
  replaces the static `order` list with a live per-state urgency ranking;
  `_advance_forced_edd` steps the protected EDD lineage; `_prune` takes an explicit `keep`
  argument to guarantee that lineage survives every cut; `_batch_orders` (permutation
  enumeration of a fixed batch) is gone, replaced by dynamic per-step block choice.
- **First version regressed badly, not a design flaw -- a real performance bug:** the
  initial implementation called the expensive lookahead-based `_prune` (a LOOKAHEAD=16
  rollout per ranked candidate) on every SINGLE block placed, instead of amortizing it over
  a small batch the way the static design did. Diagnosed directly: a step-logged run showed
  construction stuck at `beam=1` (full emergency degradation) from step 72/150 onward, with
  steps 72-150 (79 of 150 blocks -- more than half the instance) all completing inside a
  0.7-second window at the very end of the budget, i.e. construction blew its entire time
  allotment on the first 71 blocks and rushed the rest through crude single-path fallback
  placements. First-pass results confirmed the damage: prob26 15,951,761 (worse than v95 by
  +3.8% and worse than the static L16 arm by +5.1%); prob27 43,064,285 (worse than v95 by
  ~27% and worse than static EDD-L16 by ~14%) -- the opposite of the intended fix.
  - Fix attempt 1 (batching the prune cadence to once per `AG_MACRO`=3 blocks, matching the
    old batch cadence, via a new `_expand_macro` helper) alone did NOT change the result at
    all (byte-identical objective, same emergency-collapse point) -- proving the dominant
    cost was not prune FREQUENCY but the sheer combinatorial branching volume: `choose_n x
    place_branch` branching repeated at EVERY inner step of a macro, compounding
    multiplicatively across the macro before the (still LOOKAHEAD=16) rank ever runs, on
    top of the per-call cost of geometric candidate generation growing as more blocks
    accumulate per bay through construction.
  - Fix attempt 2 (reduce branching directly: `AG_BEAM=6 AG_FRONTIER=8 AG_CHOOSE=2
    AG_PLACE_BRANCH=2 AG_LOOKAHEAD=6`, keeping `AG_MACRO=3`) completed the full 150-block
    prob26 instance in 40.7s with NO emergency collapse (`beam=6` sustained throughout),
    raw objective 14,711,145 -- already beating v95 (15,363,672) by -4.4% before polish.
- **Final measured results, full 300s budget with polish, this reduced-branching
  configuration:**

  | instance | raw | polished | vs v95 | vs static-batch L16 | elapsed |
  |---|---|---|---|---|---|
  | prob26 | 14,711,145 | **14,588,676** | **-5.05%** (beats 15,363,672) | -3.9% (beats 15,180,841) | 47.9s |
  | prob27 | 39,681,512 | 39,259,385 | worse (~+16%) | -3.8% worse (beats neither yet) | 44.4s |
  | prob27 (scaled up: `AG_BEAM=8 AG_LOOKAHEAD=10`) | 36,952,404 | **36,617,606** | worse (~+7-8%) | **-3.2%** (now beats 37,808,843) | 95.8s |

  prob27 improved substantially and monotonically with more budget/branching (43.0M -> 39.3M
  -> 36.6M) and now beats the static-batch arm, but still falls ~7-8% short of v95 with
  budget still available (95.8s of 300s used) -- not exhausted, but not yet demonstrated to
  close the gap either.
- **Gate status: NOT CLEARED.** The user's integration gate requires beating references on
  at least two heavy probes; only prob26 clears it (-5.05%), prob27 does not yet. Per
  standing instruction, `dev/access_graph_beam.py` stays isolated -- **no integration into
  v95, no full-40**, regardless of prob26's win, until prob27 (or a second heavy probe)
  also clears. Continuing to tune prob27's budget/branching further is a live option (the
  trend is favorable and budget remains unused) but was not pursued further this session to
  avoid open-ended tuning without a checkpoint.

---

## AUTHORITATIVE CORRECTION (2026-07-17) — v97 access-graph owns hidden P2 = 31,368

Any earlier METHODS_LOG note crediting the bad server v95 (`archive/artifacts/submission_v95_dense_split15.zip`)
with the hidden-server P2 = 31,368 win is **corrected**: that win came from
`archive/artifacts/submission_v97_access_graph_12m.zip` (sha256 `fe3e8a4e...`), the from-empty access-graph
portfolio. v97 also produced local **prob_26 = 12,949,578**. The access-graph constructor is the
proven new direction for the hidden-P2 mechanism. See SUBMISSION_LOG.md "AUTHORITATIVE CORRECTION
(2026-07-17)" for the full artifact diff. Historical entries left intact for the reasoning trail.

---

## 2026-07-18: v100/v101 throughput attempts rejected; v102 extreme-core router passes focused gate

- `archive/workspaces/submission_v100_work`: exact top-k fused candidate scanning was proved 2,000/2,000
  decision-identical on both prob26 and prob38. Repeated use of the existing one-winner C API was
  slower; a new one-pass native top-k kernel only cut prob26 construction by about 3.5%. Concurrent
  gates then reproduced native signals 135/139. The branch is experimental and must not ship.
- `archive/workspaces/submission_v101_parallel_work`: full-budget access and core arms in separate forkserver workers
  were strong when run alone (prob26 12,949,578; prob38 53,387,249), but a 12-worker stress gate
  crashed 5/6 parents with SIGSEGV/SIGBUS. Parallel native solving is incompatible with the local
  BATCH=8 protocol and is rejected.
- `archive/workspaces/submission_v102_router_work`: safe sequential version. It precomputes the core's normal Phase-1
  baseline, reuses that exact feasible seed later, and compares access rung0 to it. Access settlement
  is skipped only for an extreme core signal (`rung0 / baseline >= 0.90`); all ambiguous cases retain
  v99's access settlement. No instance IDs or static classifier.
- Focused 300s gate, authoritative checker:

  | instance | v99 direct reference | v102 | delta |
  |---|---:|---:|---:|
  | prob26 (access/P2 lineage) | 12,949,578 | **12,949,578** | exact tie |
  | prob33 (ambiguous, no skip) | 12,631,621 | **12,621,888** | -9,733 (-0.08%) |
  | prob38 (extreme core, skip) | 55,209,635 | **53,387,249** | -1,822,386 (-3.30%) |

- This cleared the focused gate and fixed v99's known prob38 budget dilution without sacrificing the
  prob26/hidden-P2 basin. The subsequent T=300/BATCH=8 full-40 was **187,178,918**, 40/40 feasible,
  versus v99's 187,373,507 (**-194,589, -0.104%**), W/T/L 7/27/6. Largest wins: prob38 -847,994,
  prob31 -366,414, prob32 -222,827. Largest losses: prob27 +636,320, prob33 +496,902,
  prob28 +102,074. The net clears promotion; v102 is the canonical local base.

## 2026-07-18: v103 access-first router REJECTED — isolated-probe gate was misleading, full-40 regresses -1.38%

`archive/workspaces/submission_v103_router_work`: restores access-first ordering (construct_rung0 before the core
baseline, matching v99), computes the core baseline afterward, and skips access settlement only
when `rung0 / baseline >= 0.75`. Motivation was a focused single-instance probe gate (run one
instance at a time, full CPU, no contention) showing p27 = 34,005,305 (a large win vs v102's
36,014,795) and p26/p33/p38 roughly holding.

**Full-40 T=300/BATCH=8 gate (the real yardstick) FAILED decisively**: **189,762,300**, 40/40
feasible, vs v102's **187,178,918** (**+2,583,382, +1.38% WORSE**). W/T/L vs v102 = **1/31/8**.
p27's isolated "decisive win" evaporated under BATCH=8 contention: 34,005,305 (isolated) →
36,961,438 (contended) — an 8.7% degradation from contention alone, ending up as a +2.63% LOSS
vs v102, not a win. Every non-tied cell except prob_39 (-0.07%, noise) is a loss: prob_22 +14.85%,
prob_34 +10.74%, prob_32 +4.54%, prob_31 +2.21%, prob_38 +1.56%, prob_27 +2.63%, prob_40 +0.42%.

**Root cause, confirmed by direct code inspection (not guessed):** `core.algorithm` clears
`_blk_memo`/`_base_packs`/`_order_keys` at its own entry (`_v95_core.py` ~4197-4199), and
`myalgorithm.py` step 3 already clears them again before the baseline run — so nothing from
access construction survives as shared computational state into the core arm. The *only* real
effect of access-first ordering is the wall-clock tax: `access.construct_rung0` unconditionally
burns ~80-99s (33% of 300s, capped 105s) before baseline/core ever start, regardless of whether
`core_skip_ratio` later decides to skip settlement. Diagnostic (isolated, non-contended) run:
p27 rung0/baseline ratio = 1.07, p38 ratio = 0.94 — both clear the >=0.75 skip threshold and
take the identical "skip settlement, go straight to core" branch. So the settle/skip decision
does NOT distinguish p27 from p38 at all; both pay the same construction tax and both hand the
remainder to core. What differs is whether each instance's core arm is budget-starved: p38 was
already proven sequentially unreachable below 54.45M without the full 300s (see
`ogc2026_congestion_lb`/v99 forensics), so any up-front tax costs it directly; p27 is apparently
budget-starved too under contention even though the *isolated* probe had enough slack to absorb
the tax and still land in a better core basin. BATCH=8 contention roughly halves-to-quarters the
effective CPU each process gets, which shrinks everyone's slack — exactly the instances with the
least core-budget headroom (dense/tardiness-bound: 22/27/31/32/34/38/40) are the ones that lose.

**Verdict: v103 REJECTED, not promoted.** v102 remains the canonical local base
(187,178,918). Lesson for future router/portfolio work: single-instance focused probes MUST be
run under the same BATCH=8 contention as the full-40 gate, or they will systematically
overstate any lever that spends wall-clock time up front (construction, access arms, restarts)
on instances that are budget-sensitive under contention. The focused-probe methodology used for
v103's four instances (dev/focused_submission_v103_router_work_*.json,
dev/v103_probe_p38.json) is unreliable for this reason and should not be trusted alone again —
always confirm with a contended full-40 before claiming a win.

Result: `dev/full40_v103_router_300.json`. Router diagnostic script used:
`/tmp/claude-1000/.../scratchpad/diag_router.py` (ad hoc, not persisted — reproducible from
`myalgorithm.py`'s own budget-computation code if needed again).

## 2026-07-18: Zero-cost static basin selector REJECTED — LOOCV regret 7.8%, gate FAILED

Built `dev/basin_selector.py`: offline dataset of 40 instances x free pre-search features
(block/bay counts, area/fill norms, release/due/proc slack quantiles, temporal-overlap
concurrency, an argmax-preferred-bay "crane-conflict" proxy, w1/w2/w3 ratios, bay-preference
concentration/entropy, shape aspect stats — 24 features total, no instance IDs), labeled by
whichever of the three full-budget engines {v95, v98, v102} has the lowest measured full-40
objective per instance (3-way oracle = 181,892,917, confirmed exactly against
`dev/full40_v95_hybrid_stableblob_300.json` / `_v98_access_layout_12m_300.json` /
`_v102_router_300.json`). Label distribution is skewed: v95=19, v98=18, v102=3.

Fit a small greedy regret-loss CART (custom, not sklearn — leaf value = whichever arm
minimizes summed leaf objective; split chosen to minimize resulting total objective) at
max_depth in {1,2,3,4} x min_leaf in {3,5,8}, gated by leave-one-instance-out.

**Best config (depth=3, min_leaf=3): LOOCV predicted total 196,075,006, regret +14,182,089
(+7.80%) vs the 181,892,917 oracle. Gate required <=183,000,000 (~0.6% regret budget).
FAILED by a wide margin at every depth/min_leaf combination tried** (7.80%-9.83% regret
across the whole grid; more depth did not help, confirming overfitting rather than
underfitting is not the issue — the ceiling is data volume, not tree capacity).

**Root cause:** v102 is the oracle-best arm on only 3/40 instances, but where it wins it wins
by a lot (prob_38: v102=54.36M vs the next-best v98=61.14M, a 6.78M gap). LOOCV necessarily
holds out each of those 3 examples in turn with only 2 remaining v102-labeled instances to
learn from, so the tree essentially never learns to route to v102 for a held-out instance
that resembles the v102 basin. A single wrong call on prob_38 alone contributes 6.78M of the
14.2M total regret (48%); prob_26 (access-basin, v98 by 2.84M) and prob_30 (v98 by 1.82M) are
the next two largest contributors. Three misclassified rare-but-high-stakes instances account
for over 80% of the failure.

**Verdict: axis REJECTED per the pre-registered gate.** No full-40 run was executed (protocol:
gate must clear before spending a full-40 budget). This is a genuine negative result, not a
tuning failure — 40 instances is too few to learn a reliable router for a class that is both
rare (3/40) and high-variance in stakes; more features or deeper trees cannot fix a 3-example
minority class under LOOCV. A static selector over these three basins would need either (a)
many more labeled training instances than the 40 public ones, or (b) a hand-written rule for
the v102-specific basin (e.g. an explicit feature that isolates "needs full core budget,
dense/tardy" instances) rather than a learned split — but per this task's own prior finding
(v103 rejection, same day), no cheap structural feature was found to cleanly separate that
class either. The complementary-basin idea itself may still have merit, but a data-driven
static selector is not currently the way to capture it.

Script: `dev/basin_selector.py` (kept — reusable if the label set or instance count changes).

## 2026-07-18: Binary v95/v98 selector with v102 abstention REJECTED — nested-LOOCV FAILED all 3 gates but one

Per correction: v102 is oracle-best on only prob_37/38/39 (v102-vs-v95 combined edge there is
small per the request framing), so `dev/basin_selector_binary.py` drops v102 as a learned
class. Binary label = argmin(v95, v98) per instance (oracle 182,028,318, distribution
v95=22/v98=18). Each leaf commits to the majority binary arm only if leaf purity (fraction of
instances agreeing with the per-instance binary label) clears a tunable threshold; otherwise
it abstains to the canonical v102 fallback. Hyperparameters (depth in {1,2,3}, min_leaf in
{3,5}, purity threshold in {0.6,0.7,0.8,0.9,1.0}) were chosen by NESTED leave-one-out: for
each of the 40 outer held-out instances, the grid was scored by an inner LOOCV over the
other 39 only (7min wall, ~46K tree fits), so no threshold was tuned on the instance it was
later evaluated on.

**Nested-LOOCV predicted total: 188,800,433. Regret vs the 3-way oracle (181,892,917):
+6,907,516 (+3.80%).** Routed: v95=10, v98=1, v102(fallback)=**29/40**.

**Gate 1 (total <= 184M): FAIL** (188.8M). **Gate 2 (max single-instance regret <= 1M): FAIL**
(prob_26 regret 2,840,750 — routed v95 but true best is v98 by 2.84M). **Gate 3 (prob_38 never
routes to v98): PASS** (routed v95, correctly avoiding the specific 6.78M mistake the 3-way
tree made) — so the targeted fix worked exactly as designed, but at a cost the abstention
mechanism didn't anticipate: it over-abstains globally (29/40 instances fall back to v102)
because purity thresholds selected by nested LOOCV skew conservative on this little data, and
v102 is a poor default for the 37/40 instances where it is NOT the true best arm. The next
four worst regrets are all abstention-driven or binary misses unrelated to prob_38: prob_33
(abstained to v102, true best v95, -1.11M), prob_23 (-714K), prob_37 (abstained the WRONG
way — routed v98 instead of recognizing its own v102 basin, -701K), prob_24 (-423K).

**Verdict: axis REJECTED. STOPPING per protocol** ("stop if the binary-with-abstention gate
fails") — no free pre-search router build, no full-40 run. The targeted fix (protect
prob_38-class rare wins) worked in isolation (gate 3 passed), but the abstention mechanism
that makes it safe for prob_38 also makes it unsafe everywhere else: with only 40 samples,
nested LOOCV cannot pick a purity threshold that is simultaneously tight enough to avoid
routing confidently-wrong binary calls and loose enough to avoid defaulting to the (usually
suboptimal) v102 fallback on the 37 instances where it doesn't apply. This confirms the
broader conclusion from both selector attempts: a purely data-driven static router, learned
or abstaining, does not have enough training signal at N=40 to beat the sequential-portfolio
approach's own contention problem. The static-selector axis (three-way and binary-abstain
both) is now closed; v102 (187,178,918) remains canonical.

Script: `dev/basin_selector_binary.py`.

## 2026-07-18: In-place core throughput acceleration STOPPED — no >=15% fusible Python region under contention

Profiled the v95-core reinsertion/make-room engine in isolation (`core.algorithm` called
directly, bypassing the router) while its real BATCH=8 batch-mates ran concurrently as
filler load, matching full40.py's actual contention exactly. Script: `dev/profile_contention.py`
(spawns the target instance's 7 real batch-mates as subprocess filler, cProfiles the target's
core-engine call in-process). Ran prob_27 (batch 25-32, T=110s) and prob_38 (batch 33-40,
T=110s) on `archive/workspaces/submission_v102_router_work`.

**Category breakdown (tottime as % of total wall, contended):**

| category | prob_27 | prob_38 |
|---|---:|---:|
| already-native (`_fastslot.scan_best`, `find_slot*`) | 40.0% | 24.8% |
| candidate generation (`_fastcand.gen_ranked`, native) | 7.0% | 9.6% |
| per-bay/orientation loop glue (Python: `_try_place_block`, `_scan_candidates`, `_scan_cbatch`) | 3.5% | 1.9% |
| incremental feasibility (Python: `_incr_feasible_insert`, `_blk`, `_fast_collisions/entry/exit`) | 6.0% | 2.4% |
| objective-delta (Python: `_compute_objective_approx`) | 1.2% | 1.1% |
| generic C-builtin call overhead (max/min/round/dict.get, scattered across the whole program) | 6.4% | 8.2% |
| ortools CP-SAT (separate re-timing phase, not the reinsertion engine) | 14.7% | 4.4% |

**Safely-scoped candidate-scan Python cluster total (loop glue + incremental feasibility +
objective-delta -- i.e. everything that is genuinely private to the reinsertion engine and
does NOT also back the untouched authoritative checker or baseline construction): 10.7%
(prob_27), 5.4% (prob_38). Both below the pre-registered 15% gate.**

An earlier, cruder pass (grouping in generic `utils.py` geometry helpers -- `_bounding_box`,
`_translate_verts`, `Block.__post_init__`, etc.) initially read 18.2%/21.4%, which would have
cleared the gate. Call-graph attribution via `pstats` callers showed this was an artifact:
those helpers are shared by `Block.__init__` calls from baseline construction
(`baseline_greedy.py`), the reinsertion engine (`_v95_core.py`), AND `check_feasibility`
itself (`utils.py` lines ~903/1151/1331/1341/1374) -- the untouched authoritative checker the
task requires as ground truth for shadow validation. cProfile also merges all
dataclass-generated `__init__` methods under one synthetic `('<string>', 2, '__init__')` key
regardless of which dataclass, so naive caller-count attribution is unreliable here. Since
fusing shared geometry primitives would risk altering the independent oracle's behavior (or
require porting baseline construction too, out of scope for "the main v95-core
reinsertion/make-room engine"), only the genuinely private cluster counts, and it does not
clear the gate on either instance.

**This corroborates the project's own earlier finding** (`ROADMAP_v38_v47.md`, "v40 REVISED"
note, pre-dates this session): "v39 engine profile (prob_38): 71% is already in the two C
kernels (scan_best 50%, gen_ranked 21%); ... Porting [_incr_feasible_insert] = ~7% ceiling at
high correctness risk. Throughput is near its floor." The contention-aware remeasurement here
confirms it still holds: native kernels are 34-47% of wall time, remaining engine-private
Python is single digits to ~11%, and no part of it is concentrated enough in one region to
justify a native-fusion port (100K-call shadow validation, exact tie-break/geometry parity,
contention gate) for a realistic return well under the >=15% threshold the task itself set as
the bar for proceeding.

**Verdict per the task's own pre-registered protocol: STOP.** No further steps (native
fusion, shadow harness, contention gate, full-40) were attempted -- there is no qualifying
region to fuse. In-place core throughput acceleration cannot realistically close the ~7M gap
to 180M; the task's own fallback applies: the next productive axis is a genuinely new global
constructor, not another local-repair/throughput lever. v102 (187,178,918) remains canonical.

Scripts: `dev/profile_contention.py`; pstats: `dev/profile_contention_p27.pstats`,
`dev/profile_contention_p38.pstats`.

## 2026-07-18: CP-SAT worker-count / phase ROI audit — gate FAILED, no promotion, no full-40

Per request: audited `cp_retime.py` (the only CP-SAT phase that actually fires on p26/27/33/38 --
`full_cpsat.py` is size-gated to <=120 blocks and all four targets are 150-250 blocks;
`tardy_clear.py`/`cpsat_repair.py`'s dominance paths need Z1<=100 and these instances have
Z1 in the thousands; `rich_cpsat.py` defaults off). All four CP-SAT modules hardcode
`num_search_workers=8`; made it env-tunable (`OGC_CPSAT_WORKERS`) in a scratch copy
`submission_v104_cpworkers_work` (cp_retime.py only -- scheduling knob, no other change).

**Method:** `dev/phase_roi_audit.py` runs prob_26/27/33/38 (instrumented, timestamped stdout)
simultaneously alongside 4 filler instances (prob_1-4) -- 8 concurrent processes, matching
real BATCH=8 contention -- once per worker config (8/2/1), T=300s. `dev/parse_phase_roi.py`
turns each run's `[Alg]` phase prints into start/end objective, seconds, gain/second.

**Aggregate four-cell result (gate required >=1M improvement):**

| config | total | delta vs w8 |
|---|---:|---:|
| w8 (current v102 default) | 117,569,293 | -- |
| w2 | 117,484,902 | -84,391 (-0.07%) |
| w1 | 119,119,279 | +1,549,986 (+1.32% WORSE) |

**Per-cell (gate required no cell >1% regression, p26 fixed at 12,949,578):**
p26 identical across all three configs (12,949,578 -- access-basin instance, core-arm worker
count is irrelevant to its final answer). p27 improved under both w2 (-2.37%) and w1 (-0.13%).
**p33 regressed +6.57% (w2) and +7.05% (w1) -- both blow through the 1% regression cap.**
p38 near-flat at w2 (-0.05%) but regressed +1.30% at w1.

**Gate verdict: FAIL on both alternatives.** w2's aggregate "improvement" (-84K, -0.07%) is
two orders of magnitude short of the +1M bar and is entirely a wash between p27's win and
p33's loss; w1 is a net loss. Per protocol, full-40 was NOT run and neither config was
promoted.

**Root-cause finding (more specific than the worker-count hypothesis):** CP re-timing's
per-phase ROI is genuinely low relative to other phases (879-6,841 gain/s vs Phase2's
100K-550K gain/s and FinalEject's typically 35K-120K gain/s), but the wall time it consumes
is NOT primarily explained by worker count -- it is explained by **CP-SAT's own internal
`max_time_in_seconds` cap becoming unreliable under contention**. `cp_retime.retime()` caps
each bay's solve at `per_bay_t=15s` (env `OGC_CP_RETIME_T`); with 3 bays (p26/p33/p38 all have
3 bays) the nominal ceiling is 3x15=45s. Observed wall time at w8: **p26=136.4s (3.0x over
nominal), p38=156.7s (3.5x over nominal)**, p33=40.0s (close to nominal), p27 (2 bays,
nominal 30s)=31.4s (at nominal). So on 2 of 4 cells the phase overran its own budget by
roughly 3x in real wall-clock time -- the internal CP-SAT watchdog thread is itself getting
starved under 8-way process contention, not honoring its wall-clock cap. Reducing worker
count did NOT fix this reliably: at w1, cp_retime silently found n=0 improving bays on
p27/p33/p38 (single-threaded search failed to beat the warm-start within the same 15s cap)
while STILL taking comparable or longer wall time on p26 (164.9s, worse than w8's 136.4s).
The freed time landed in FinalEject, whose own ROI is not fixed -- on p33 FinalEject's
gain/s collapsed from 66,170 (w8) to 34,268 (w2) to 10,638 (w1) as CP re-timing's setup
quality degraded, showing a path-dependence loss (CP re-timing's schedule improvements feed
a better starting point for the ejection-chain phase) on top of the wasted time itself.

**Implication:** the fix is not the `num_search_workers` knob (tested, does not clear the
gate) -- it would need to be a harder EXTERNAL wall-clock cap on `cp_retime.retime()`
independent of CP-SAT's own (apparently contention-unreliable) internal timer, e.g. checking
`time.monotonic()` between bays more defensively or shortening `OGC_CP_RETIME_T` to
compensate for the observed ~3x contention inflation. That specific fix was NOT tested this
session (out of the originally scoped worker-count matrix) and would be the natural next
narrow experiment if pursued.

v102 (187,178,918) remains canonical; `submission_v104_cpworkers_work` is a scratch
diagnostic copy, not a candidate for promotion.

Scripts: `dev/phase_roi_audit.py`, `dev/parse_phase_roi.py`. Raw logs:
`/tmp/.../scratchpad/roi_{w8,w2,w1}_p{26,27,33,38}.log` (session-scoped scratch, not
persisted in-repo).

## 2026-07-18: CP-retime T=4 + hard guard REJECTED — passed the 4+4 proxy gate, FAILED the real full-40

Per the narrowed request (worker-count axis closed; test budget removal instead), built
`archive/workspaces/submission_v105_cpretime_work` (= v102 + a hard between-bay wall-clock guard in
`cp_retime.retime()`: caps total phase time at `per_bay_t * n_bays * 1.5`, checked via
Python's own `time.monotonic()` independent of CP-SAT's internal `max_time_in_seconds`
watchdog, which the prior audit showed becomes unreliable under contention). Tested two
configs on the SAME 4-target (p26/27/33/38) + 4-filler (p1-4) BATCH=8 contention harness
used for the worker-count audit, T=300s:

- **Config A (`OGC_CP_RETIME_T=4`):** 4-cell total 115,719,055 vs the w8/T=15 reference
  117,569,293 -- **-1,850,238 (-1.57%)**. p26 unchanged (12,949,578); p27 -3.20%; p33
  +0.95% (under the 1% cap); p38 -1.43%. All feasible. **Cleared the pre-registered gate**
  (>=500K aggregate, no cell >1%, p26 fixed, all feasible).
- **Config B (`OGC_CP_RETIME=0`, fully disabled):** 4-cell total 120,913,102, **+2,843,809
  (+2.84% WORSE)** -- confirms CP re-timing is genuinely net-positive when it fires; the
  problem was time management, not the phase's existence. p38 in particular matched its
  raw post-engine value exactly (56,257,423), meaning nothing after Phase 2 improved it at
  all without CP re-timing.

Per protocol (T=4 won), integrated it into `archive/submissions/submission_v106_cpretime_t4` (= v102 +
`cp_retime.py`'s hard guard + default `OGC_CP_RETIME_T` changed 15 -> 4) and ran the REAL
full-40 T=300/BATCH=8 gate (not a proxy).

**Result: 187,610,309 vs v102's 187,178,918 -- +431,391 (+0.230% WORSE). W/T/L = 3/29/8.
GATE FAILED. Rejected, not promoted.**

The proxy's predictions did not transfer to the real batches at all: p27 was predicted
-3.20% but came back an exact tie (36,014,795, byte-identical to v102); p38 was predicted
-1.43% but came back +0.16% worse; p33's predicted +0.95% regression flipped to a tiny
-0.10% win. Worse, **two instances outside the tested set regressed significantly: prob_31
+2.21% and prob_32 +5.02%** -- both share prob_27's real batch (25-32), which my proxy
(p26/27/33/38 + fillers p1-4) never actually replicated, since the true batches are
[25,26,27,28,29,30,31,32] and [33..40], not an arbitrary 4-target-plus-4-cheap-filler mix.

**This is the same lesson as the v103 rejection, applying one level deeper:** even a
"realistic" BATCH=8 proxy harness (real target count, real contention level) does not
reproduce the real full-40 gate if its filler composition doesn't match each target's
actual production batch-mates -- the specific instance mix sharing the CPU matters, not
just the process count. A change validated against synthetic filler load is still an
isolated/proxy result relative to the true gate and cannot be trusted without the real
full-40 confirmation, exactly as `feedback_full40_yardstick` and the v103 postmortem already
established; this session re-learned it for a cheaper (4-cell) proxy rather than a
single-instance one.

**Verdict: v102 (187,178,918) remains canonical.** `archive/workspaces/submission_v105_cpretime_work` and
`archive/submissions/submission_v106_cpretime_t4` are rejected scratch artifacts, not for promotion. The hard
between-bay wall-clock guard itself is a plausible robustness improvement in isolation
(matches the diagnosed CP-SAT-timer-under-contention bug) but shortening the default budget
to T=4 net-regresses the real full-40, and the two are not separable from this run alone
(the guard was present in both configs A and B, so its effect on its own, at the ORIGINAL
T=15 default, was never isolated). CP-retime scheduling is closed for tonight per protocol.

Results: `dev/full40_v106_cpretime_t4_300.json`. Scripts: `dev/phase_roi_audit.py`,
`dev/parse_phase_roi.py` (both reused/generalized this round).
