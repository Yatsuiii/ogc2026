# OGC 2026 Shipyard Optimization: repository research review

## Executive finding

The strongest verified solver in the repository is **v39**, not the later experimental v41. v39 combines the mature reinsertion/restart architecture with block memoization, a small CP-SAT reserve, and a last-blocker cache. Its two full-40 comparisons against v36 are positive but noisy. The completed v41 result, which is not yet reflected in the narrative log, is 3 wins / 27 ties / 10 losses and mean **+3.55% worse** than v39.

The project has strong evidence that:

- tardiness is entirely interaction-induced on the 40 public instances;
- order and assignment select materially different search basins;
- simple one-shot area/load assignment surrogates are inferior to reactive free search;
- exact feasibility gates and keep-best state tracking are essential;
- compiled geometry/slot/candidate kernels materially improved the mature architecture;
- budget displacement can make an individually monotone phase regress the full pipeline.

The project does **not** yet have strong evidence that local on-time recovery, richer placement, global assignment, or integrated crane-aware repacking are closed. Several closure claims exceed what their experiments test.

No solver code was changed during this review.

## Evidence standard and repository limitations

I used the following hierarchy:

1. official checker semantics and source behavior;
2. raw experiment outputs and full-40 JSON files;
3. controlled A/B results with a faithful comparator;
4. board submissions, when the server instance was known unchanged;
5. report interpretation.

Reports are treated as claims, not ground truth.

Important archival limitations:

- Root `README` files are empty.
- `BROKEN_ASSUMPTIONS.md` was absent rather than present-but-empty.
- Source archives for v1, v2, and v6 are not available under those names.
- The latest solver directories and much of `research/` and `dev/` are untracked in the current Git worktree.
- The board’s P3 instance changed during the project. Earlier P3 deltas cannot be attributed to solver changes across that boundary.
- The v42 investigation is explicitly incomplete, and its two profiling scripts do not instrument what their headers claim.

---

## 1. Current architecture

### Verified tip

The evidence-backed tip is [archive/submissions/submission_v39](archive/submissions/submission_v39), with [archive/submissions/submission_v41](archive/submissions/submission_v41) an unsuccessful experimental branch. v39 is a single-file orchestration layer around the official baseline and checker, plus three compiled hot-path extensions and CP-SAT modules.

### State representation

The engine stores:

- one assignment per block: bay, integer `(x, y)`, orientation, entry, and exit;
- per-bay placed `Block` objects;
- per-bay schedules;
- per-bay workload totals;
- a best-true-objective snapshot.

The optimization state is therefore a coupled assignment–placement–timing state, but most moves modify one block or a small neighborhood at a time.

### Objective

The checker computes:

`w1 * Z1 + w2 * floor(Z2) + w3 * Z3`

where:

- `Z1` is total tardiness;
- `Z2` is the maximum normalized workload difference across bays;
- `Z3` is total preference regret, `max preference - chosen-bay preference`.

`w1` usually makes tardiness dominant, but the solver should not assume a formal lexicographic objective.

### Feasibility semantics

The official pipeline checks five classes of conditions:

1. valid assignment and duration/timing;
2. crane entry reachability;
3. crane exit reachability;
4. boundary and same-layer temporal collision;
5. chronological replay, with exits processed before entries at equal time.

These details matter. Several research models approximate or partially encode them, and Stage-5 tie ordering is a real source of model/checker mismatch.

### Structural decomposition

For a fixed bay assignment, feasibility and tardiness decompose by bay: there is no global crane shared across bays in the checker. Z3 is block-separable. Z2 is the only direct cross-bay objective coupling.

This makes a master assignment plus independent per-bay subproblems a valid conceptual decomposition. It does not make the subproblems easy: each still couples irregular placement, temporal overlap, and directional crane reachability.

### Placement representation

The dominant representation is bounding-box edge contact:

- candidate x coordinates derive from bay boundaries and placed-block right edges;
- candidate y coordinates derive from boundaries and placed-block top edges;
- Cartesian products are ranked by AABB overlap/top position and capped;
- exact polygon/crane checks decide feasibility.

The current engine commonly caps at 16 candidates. CP-SAT modules use small incumbent-plus-corner candidate sets. The representation, not just its implementation speed, is therefore a first-order architectural decision.

### Compiled extensions

- `fastgeom`: conservative polygon-overlap predicate used in hot feasibility checks.
- `fastslot`: earliest-slot and batch candidate scanning.
- `fastcand`: candidate generation/ranking.

Shadow and identity tests support decision equivalence for the intended data. All public polygons have at most 12 vertices, below the C extension’s 64-vertex fixed buffer. `fastgeom` deliberately permits conservative false positives but was tested for no false negatives on captured workloads; this may prune feasible moves but should not admit infeasible ones.

### Validation and submission

Every serious phase is followed by the official full checker before adoption. Benchmarking uses `run_one.py`, `full40.py`, component breakdowns, shadow comparisons, and board submission logs. Submission directories bundle solver source, official baseline/checker, and masked compiled extensions.

---

## 2. Optimization pipeline

| Phase | Current behavior | Research interpretation |
|---|---|---|
| Safety fallback | Builds a globally serialized feasible solution before optimization; alarm protects return | Correct operational safeguard |
| Phase 1: baseline | Official EDD greedy baseline with patched fast primitives and practical time cap | Strong incumbent generator, but baseline runtime can consume most budget on dense cases |
| Repair/gate | Full checker plus targeted repair | Load-bearing correctness layer |
| Phase 1.5: assignment MIP | Conflict-pair Gurobi hints, applied geometrically, adopted only on full improvement | Empirically useful in at least one board A/B, but objective has a preference-sign defect and no bay-fit constraints |
| Phase 2/3: reinsertion engine | Strict-descent single-block placement/timing, make-room moves, ejection chains, and workload rebalance | Core quality engine |
| Phase 4: restart portfolio | Legacy, conservative, balanced-assignment rebuilds, then 12.5% ruin/shake with EDD reinsertion | Main basin-diversification mechanism; wall-clock coupled |
| Phase 5: CP-SAT window repair | Small within-bay candidate/time windows with 5% reserve in v39 | Modest positive full-40 marginal in v38/v39; exact only over restricted candidates |
| Phase 6: CP retiming | Disabled | Shipped module is internally schema-incompatible and would no-op after a caught exception |
| Phase 7: cross-bay relocate | One-block relocation with one ejection, 10% tail reserve | Small isolated wins; reserve can regress total pipeline |
| Final return | Best fully validated incumbent | Correct |

### Main engine behavior

For each selected block, the engine removes it, explores bays/orientations/candidates, computes the earliest feasible slot, and accepts a strict approximate-objective improvement after incremental feasibility checks. It also contains:

- two-block make-room moves;
- depth-3, K=4 ejection chains;
- explicit bay relocation and swapping for Z2/Z3;
- a best true-objective tracker.

Two-bay instances get broad sweeps. Three-or-more-bay instances emphasize tardy blocks and in-loop rebalance. Move-count slicing was introduced to reduce wall-clock instability.

### Phase-4 behavior

The restart order matters because each rebuild may cost tens of seconds:

1. legacy baseline restart;
2. conservative timing restart;
3. balanced assignment restart;
4. repeated ruin/shake candidates.

The schedule-first and release-order seeds introduced in v27 are **not** in the current v39 lineage: v28 was built from v24. This is a material difference between the final report’s recommended portfolio and the verified solver.

---

## 3. Timeline of architectural evolution

### Pre-v3: initial framework

The Git history begins with an empty README and an unrelated synthetic CP-SAT/LNS scaffold. The earliest real submission archive already contains the outline of the later reinsertion engine, but v1/v2 artifacts are missing, so exact reconstruction is impossible.

### v3–v9: establish the safe hybrid

- **v3:** best-seen tracking and structured engine sweeps.
- **v4:** Gurobi bay-assignment phase.
- **v5:** official baseline update.
- **v7:** legacy/conservative restarts, shake search, plateau/slicing controls.
- **v8:** time-aware placement and entry caps; first durable board floor.
- **v9:** Gurobi disabled; P6 worsened 8.6%, motivating restoration.

### v10–v14: broad neighborhoods and budget lessons

- **v10:** ALNS/regret-2; failed badly.
- **v11:** CP-SAT/ejection/resequence/preference tail stack with fixed reserve; regressed.
- **v12:** tail-phase refinements.
- **v13:** reserve moved from engine to Phase 4; mixed board result.
- **v14:** balanced assignment restart.

The central lesson was not simply “these algorithms fail”; it was that reserve placement and phase opportunity cost dominate wall-clock outcomes.

### v15–v21: speed becomes architecture

- **v15:** NumPy candidate overlap.
- **v16:** bounding-rectangle memoization.
- **v17:** polygon-key memoization; marginal.
- **v18:** exact per-layer AABB prefilter; slower, abandoned.
- **v19:** custom geometry and wall-clock slicing; volatile.
- **v20:** compiled geometry plus move-count slicing; major gains.
- **v21:** trusted conservative C overlap and hotter loops; more throughput, with a P4 board loss.

### v22–v27: restart quality and representation research

- **v22:** broader shake diversity; dead.
- **v23:** rebuild gate; local short-budget win, server no-op.
- **v24:** EDD shake reinsertion; clean P4 improvement.
- **v25:** due-spread assignment seed; regression.
- **v26:** Z1=0 tiebreak work.
- **v27:** schedule-first and release order seeds; promising harness evidence, unclear shipped value.

The organizer-side P3 change occurred in this era and invalidates cross-boundary P3 causal claims.

### v28–v36: compiled placement pipeline

- **v28:** compiled earliest-slot search, based on v24.
- **v29:** CP retiming module, later disabled.
- **v30:** size gate based on the then-misread P3 cliff; not shipped.
- **v31:** cross-bay tail phase.
- **v32:** slot-call marshalling reduction.
- **v33:** ejection enabled.
- **v34:** compiled candidates.
- **v35:** virtual scan and stacked speed/quality changes.
- **v36:** C batch scan; 10W/30T/0L over v35 at 300 seconds.

### v37–v41: full-40 gating and endgame experiments

- **v37:** exact block memoization; weak at 180 seconds, modest at 300.
- **v38:** 5% CP-SAT reserve; 6W/31T/3L, mean −0.74% versus v36.
- **v39:** v37 + v38 + last-blocker cache; 23W/15T/2L, mean −4.03% in one run and 20W/18T/2L, mean −3.25% in an independent confirmation versus v36.
- **v40:** Z1=0 MIP tiebreak; reserve cost makes it a wash or loss.
- **v41:** small-instance stabilizer; completed gate is 3W/27T/10L, mean +3.55% versus v39, so it should be shelved.
- **v42 investigation:** incomplete; no new architecture is justified by its current measurements.

---

## 4. Major discoveries

### 4.1 All observed tardiness is interaction-induced

Across the 40 public instances and 7,500 blocks:

`due - release - processing >= 0`

for every block. No block is individually late before assignment, placement, and crane contention. This is a strong invariant and shifts research away from intrinsic due-date infeasibility.

### 4.2 Fixed assignment produces a real decomposition

Once bays are fixed, all physical feasibility and Z1 scheduling separate by bay. This is the cleanest hidden structure in the problem and supports master/subproblem formulations.

### 4.3 Search basin matters

Construction order and assignment can lead to different engine-final solutions. The strongest controlled seed file, [full40_seed_validation.csv](research/experiments/full40_seed_validation.csv), gives 26 wins / 14 ties / 0 losses for oracle best-of EDD, schedule-first, and release versus EDD, with an 11.17% aggregate Z1 reduction. That establishes basin diversity in the research harness, not yet production transfer.

### 4.4 Naive one-shot assignment loses to reactive free search

Preferred-bay, balanced-load, area peak shaving, mandatory-presence, interval congestion, and 1-D tardiness surrogates generally fail against a faithful free-search baseline on selected dense cases. The important scope is “tested surrogates,” not “assignment in general.”

### 4.5 Static geometric headroom exists

Exact-polygon greedy repacking fits the selected tardy block and co-present window in 49/50 sampled cases, including engine-converged incumbents. Therefore raw static area/packing saturation is usually not the immediate obstruction in those windows.

### 4.6 Naive static repacking does not convert through the crane

The direct conversion experiment produced 0/50 improved full-feasible solutions. For the 20 explicitly diagnosed prob_21/prob_31 failures, every failure was Stage 2 crane entry. This is strong evidence against “repack positions, retime only the target, freeze all other timing.” It is not evidence against joint position-and-time optimization.

### 4.7 Throughput mattered, but through a coupled search trajectory

Compiled geometry, slot search, candidates, and batch scanning were not mere engineering cleanup. They changed how much of the restart portfolio fit in the budget and delivered durable gains. The effect is regime-dependent rather than monotone.

### 4.8 Evaluation architecture is part of the algorithm

Full feasibility gates, best-state tracking, reserve placement, timeout fallback, and full-40 gating repeatedly determine whether a nominally good neighborhood helps. In this project, search control cannot be separated from neighborhood design.

---

## 5. Major dead ends

“Dead” below means unsupported under the tested representation, comparator, and budget. It does not imply a mathematical impossibility.

| Direction | Evidence | Defensible conclusion |
|---|---|---|
| Regret-2 ALNS / broad SA stack | v10 severe board regression | Dead as integrated in v10 |
| LAHC on existing one-block moves | +419% mid-descent, +2.55% near convergence | No benefit over spending those moves on strict descent in tested states |
| Converge-then-shake ILS | +120.8% worse | Coarse convergence scheduling destroys useful interleaving |
| More shake diversity | v22 losses and volatile trajectories | Breadth without better seed quality is not justified |
| Due-spread assignment seed | v25 regression | This assignment surrogate is dead |
| Fixed CP-SAT reserve from productive engine time | v11 regression | Reserve location is wrong |
| Large CP-SAT reserve from Phase 4 | v13 P6 regression | CP-SAT marginal does not justify that reserve |
| Simple balanced/congestion assignment | Controlled free-search A/B losses | These surrogates are dead as primary starts |
| Geometry-only peak repack conversion | 0/50 | Moving positions while retiming only the target is dead |
| Restricted cross-bay CP-SAT repair on prob_38 | Optimal incumbent in tested window | That specific window/candidate model is closed |
| Z1=0 tiebreak reserve | v40 2W/32T/6L then wash | Server-budget deployment is dead |
| Small-instance stabilizer with 50% tail reserve | v41 3W/27T/10L | Current design is dead |
| CP retiming as shipped | Disabled; assignment schema mismatch | Current integration cannot work as described |

The CP-retiming point deserves emphasis. [cp_retime.py](archive/submissions/submission_v39/cp_retime.py) expects assignment keys `entry_time` and `exit_time`, while `_parse_solution` in [myalgorithm.py](archive/submissions/submission_v39/myalgorithm.py) returns `entry` and `exit`. The caller catches the resulting exception and keeps the incumbent. The separate [cp_timing.py](research/cp_timing.py) experiment may still be valid; the production integration is not.

---

## 6. Conclusions that are strongly supported

1. **Every public block is individually schedulable on time.** This is a direct data invariant.

2. **Official feasibility is not reducible to 2-D packing.** Directional crane entry/exit and replay order are essential.

3. **For fixed bay assignment, physical feasibility and tardiness decompose by bay.** This follows from the checker.

4. **The mature strict-descent reinsertion engine is substantially stronger than the baseline.** This is supported across versions, board rows, and public instances.

5. **Simple static assignment heuristics are not competitive with reactive free search plus engine.** This is supported for the tested heuristics and budgets.

6. **Static exact-polygon packing headroom exists in the sampled peak windows.** A successful packing is constructive evidence.

7. **The tested drop-in repacks are blocked by crane-entry feasibility.** Strong for prob_21/prob_31 diagnostics; 0/50 conversion is strong for the exact tested procedure.

8. **Candidate/slot/geometry acceleration can improve final quality by changing reachable work.** v20 and v36 provide durable evidence.

9. **Keep-best adoption does not neutralize reserved-time cost.** Multiple version regressions and v41 prove this operationally.

10. **v39 is stronger than v36 on the public full 40, with some runtime variance.** Two independent runs support the direction.

---

## 7. Conclusions that are weakly supported

1. **“0/198 tardy blocks are locally unrecoverable.”** The probe tests only at-release, current-bay, frozen-neighbor, step-2 placements.

2. **“Only prob_27/prob_38 are truly area-infeasible.”** They are the only instances certified infeasible by a pooled-area lower bound; the other 38 remain undecided.

3. **“96% of overload is recoverable by reassignment.”** This is fractional area-time headroom, not a constructive assignment.

4. **“The assignment axis is closed.”** Global crane-aware assignment has not been solved or tightly bounded.

5. **“The crane-feasible geometry subset is already jointly optimized.”** The CP-SAT proof is over capped baseline candidates and a frozen exterior.

6. **“All 0/50 repack failures are Stage 2.”** The raw log diagnoses all 20 failures on prob_21/prob_31 as Stage 2; it does not record stage diagnostics for all 50.

7. **“Schedule-first is production-validated.”** It is research-harness validated; its v27 pipeline placement was late and often unreached.

8. **“The engine is converged/descent-limited.”** This alternates between reports and regimes. Main-engine fixed-outer convergence, full-pipeline wall-clock convergence, and restart-portfolio convergence are different claims.

9. **“Tardiness magnitude is not predictable.”** Random five-fold CV mixes blocks from the same instances across train/test. Leave-instance-out generalization was not tested.

10. **“Full-40 zero-loss means board-safe.”** Full-40 is the best gate available, but repeated-run variance and public-set overfitting remain.

---

## 8. Conclusions that should be re-tested

| Priority | Claim | Smallest decisive test | Effort | Probability of useful positive result | Expected upside |
|---|---|---|---:|---:|---|
| 1 | No tardy block has a recoverable on-time placement | Complete on-time entry/bay/orientation scan for the same 198 targets | 0.5–1 day | 35–50% | Medium–high |
| 2 | Phase-1.5 tests the intended assignment proxy | Correct Z3 sign and bay-fit mask in an isolated A/B | 0.5–1.5 days | 20–40% final win | Medium |
| 3 | Schedule-first transfers to production | Equal-budget first-class seed A/B in v39 | ~1 day + runtime | 30–50% | Medium |
| 4 | Main engine and Phase 4 are converged | Correct inner-loop/restart instrumentation on prob_26/38/40 | 0.5–1 day + runtime | 60–80% diagnostic differentiation | Medium |
| 5 | Richer crane-aware geometry is closed | Joint placement+timing solve on 3–5 failed repack windows | 2–4 days | 15–30% | High if positive |
| 6 | Binary tardiness predictors generalize | Grouped/leave-instance-out CV | Hours | 30–50% chance of materially lower AUC | Research clarity |
| 7 | Cross-bay local optimality generalizes | Conflict-closed alternative windows and doubled candidate coverage | 1–3 days | 10–25% | Uncertain/high diagnostic |

No implementation should begin from these rows without first running the corresponding falsification gate.

---

## 9. Hidden assumptions shared across solver versions

The detailed research agenda is in [BROKEN_ASSUMPTIONS.md](BROKEN_ASSUMPTIONS.md). The most consequential shared assumptions are:

1. **Useful placements occur at bounding-box edge contacts.**

2. **ASAP timing plus neighbor exit events adequately represents timing choices.**

3. **A one-block or very small-window neighborhood can expose the important improving move.**

4. **Reactive greedy assignment is an adequate substitute for global assignment because tested one-shot surrogates lose.**

5. **Restricted-model CP-SAT optimality can be generalized to an algorithmic axis.**

6. **Locally keep-best phases are globally safe despite displacing wall-clock budget.**

7. **More hot-loop throughput corresponds to more useful descent rather than a different restart trajectory.**

8. **Research-harness results transfer when integrated late into a different wall-clock portfolio.**

9. **The public full 40 remain a representative holdout after repeated tuning.**

10. **Objective proxies are faithful enough that their failures diagnose the research axis.** The Gurobi preference sign and missing fit constraints directly violate this assumption.

---

## 10. Remaining unexplored research directions

These are conditional directions, not recommendations to implement.

### 10.1 Event-complete insertion

If A1 is false and later on-time entries exist, an insertion oracle over release, due-minus-processing, and neighbor event boundaries becomes plausible. The current “at release” probe cannot assess it.

### 10.2 Crane-aware assignment decomposition

If corrected assignment proxies beat the current Phase-1.5 model, a master bay assignment with independent per-bay placement/scheduling subproblems becomes plausible. Cuts could represent infeasible bay-time conflict sets or marginal tardiness prices.

### 10.3 Joint placement and timing neighborhoods

If richer candidates convert any of the 49 statically packable windows, a CP-SAT/MIP or hybrid LNS that moves positions and times together becomes plausible. Geometry-only repacking should not be retried.

### 10.4 Conflict-closure neighborhoods

If alternative CP-SAT windows improve when direct crane blockers are included, windows should be grown by conflict closure rather than “top tardy plus earliest destination blocks.”

### 10.5 Representation-level candidate generation

If non-corner placements are necessary, no-fit-polygon contacts, grid-1 raster candidates, or directional crane-clearance contacts become plausible. Parameter sweeps over the existing cap do not test this.

### 10.6 Dual congestion prices

If stronger bay-specific mandatory-capacity relaxations correlate with realized tardiness, time-dependent bay prices could guide both assignment and order. Current aggregate area curves are too weak to justify this yet.

### 10.7 Evaluation-aware portfolio control

If repaired profiling shows heterogeneous marginal improvement rates, adaptive phase allocation becomes plausible. A controller should compare marginal objective gain per second against Phase-4’s counterfactual, not merely use a phase-local adoption gate.

### 10.8 Group-generalized prediction

If leave-instance-out models retain useful AUC, predictors may guide block order or neighborhood selection. If AUC collapses, the current ML results should remain descriptive only.

---

## 11. Highest expected-value experiment

### Experiment

Build a **complete frozen-neighbor on-time insertion oracle** for the same 198 tardy targets used by [ontime_probe.py](research/ontime_probe.py).

This is the highest expected-value next experiment because a major closure claim rests on a probe that does not test the claim. The experiment is cheap, uses the official checker semantics, and directly distinguishes timing, bay assignment, and placement-representation failures.

### Assumption being tested

> With all other blocks fixed, no tardy target has any feasible on-time placement.

The existing experiment tests only a strict subset: at-release, current bay, step-2 grid.

### Minimal design

For each target:

1. remove the target from the incumbent;
2. enumerate every bay in which some orientation fits;
3. enumerate orientations;
4. enumerate candidate placements using both production corners and grid step 1;
5. enumerate on-time entry candidates:
   - release;
   - `due - processing`;
   - every relevant neighbor entry/exit boundary;
   - all integer entries as a verification on small cases;
6. set `exit = entry + processing`;
7. run exact official incremental checks, then the full checker for every claimed recovery;
8. classify the first recovery by:
   - at-release versus later;
   - current bay versus cross-bay;
   - production candidate versus grid-only.

Primary endpoint: number of targets with at least one fully valid on-time placement.

### Interpretation

- If recoveries occur only at later entries, the violated assumption is timing completeness; event-complete insertion becomes plausible.
- If recoveries occur only in other bays, the violated assumption is local assignment rigidity; targeted cross-bay tardy relocation becomes plausible.
- If recoveries occur only at grid-only positions, the violated assumption is candidate representation; richer placement generation becomes plausible.
- If zero recoveries remain, the local-closure claim becomes substantially stronger and joint blocker neighborhoods become the next justified scale.

### Cost and expected value

- **Implementation effort:** 0.5–1 day.
- **Compute:** modest and embarrassingly parallel, but parallel agents are not required.
- **Probability of falsifying the current broad claim:** 35–50%.
- **Expected upside if positive:** medium to high; it exposes a concrete missed move class and identifies exactly which representation must change.
- **Expected value if negative:** still high; it converts a flawed closure argument into a much stronger empirical result and prevents wasted work on single-block placement.

This experiment should precede any new solver version.
