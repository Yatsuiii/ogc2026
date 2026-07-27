# Broken assumptions: research agenda

## How to read this document

This is not a list of proposed solver features. It is a list of assumptions that have repeatedly shaped the solver family and are either false, insufficiently tested, or stated more strongly than the evidence permits.

“Confidence” below means confidence that the assumption, as stated, is unsafe to rely on. A high confidence does not imply that the opposite proposition is true. Candidate algorithms are conditional: they become plausible only if the listed falsification experiment violates the assumption.

Primary evidence sources are [METHODS_LOG.md](dev/METHODS_LOG.md), [SUBMISSION_LOG.md](dev/SUBMISSION_LOG.md), the [final research report](research/reports/final_report.md), raw [research experiments](research/experiments), raw [solver logs](research/solver_logs), the current verified solver [archive/submissions/submission_v39/myalgorithm.py](archive/submissions/submission_v39/myalgorithm.py), and the experimental [archive/submissions/submission_v41/myalgorithm.py](archive/submissions/submission_v41/myalgorithm.py).

---

## A1. A tardy block has no recoverable on-time placement with the rest of the solution fixed

1. **Statement**

   The project repeatedly treats “0/198 tardy blocks locally repositionable on-time” as evidence that single-block local repair is exhausted and residual tardiness is globally locked.

2. **Why this assumption exists**

   If no tardy block has a feasible on-time placement while other assignments are fixed, then more elaborate single-block position generation is unlikely to help. That supports spending the remaining budget on restart basins, cross-bay changes, or global construction.

3. **Historical motivation**

   The claim originated in [ontime_probe.py](research/ontime_probe.py), was promoted in [research/README.md](research/README.md), and became a closure argument in the [final report](research/reports/final_report.md). It is also used together with the cross-bay CP-SAT experiment to classify local repair as dead.

4. **Evidence supporting it**

   The probe found zero successful placements among 198 sampled tardy blocks on prob_21, prob_27, prob_38, and prob_40. It used exact geometry and the real crane checks for every tested placement. The result is consistent with the low marginal gain of restricted within-bay CP-SAT repair and with repeated rejection of simple relocation moves.

5. **Evidence contradicting it**

   The probe tests only `entry = release` and `exit = release + processing_time`; it does not search the full on-time interval `[release, due - processing_time]`. It tests only the incumbent bay, freezes every neighbor, and samples positions on a step-2 grid. Therefore it establishes only:

   > No tested block had a feasible at-release placement on the sampled step-2 grid in its current bay with all other blocks frozen.

   It does not establish that no on-time single-block placement exists. All 7,500 blocks in the 40 public instances have nonnegative individual slack, so later on-time entries are structurally possible before considering contention.

6. **Related experiments already performed**

   - [ontime_probe.py](research/ontime_probe.py): 0/198 under the restricted test.
   - [peak_repack.py](research/peak_repack.py): 49/50 sampled peak windows were statically repackable, showing substantial position headroom once neighbors move.
   - [repack_convert.py](research/repack_convert.py): 0/50 direct conversions under a different, still restricted retiming experiment.
   - Within-bay and cross-bay CP-SAT repairs: small or zero marginal gains over their restricted candidate sets.

7. **Confidence level**

   **High** that the published interpretation is unsupported. **Low-to-moderate** confidence that a complete single-block oracle will find many useful placements; the current experiment simply cannot decide that question.

8. **Candidate algorithms if the assumption is false**

   If some blocks have later on-time placements, an event-complete single-block insertion oracle becomes plausible. Candidate entry times should include release, `due - processing_time`, and all relevant neighbor entry/exit boundaries. If recoveries require another bay, targeted cross-bay tardy relocation becomes plausible. If only a small blocker set prevents recovery, a target-plus-blockers variable-neighborhood search becomes plausible.

9. **Cheapest falsification experiment**

   Re-run the same 198 targets with other blocks frozen, but enumerate:

   - every fitting bay and orientation;
   - every integer on-time entry, or the provably sufficient event-boundary set;
   - grid step 1 plus the production candidate set;
   - exact official feasibility for each candidate.

   Report separate rates for current-bay, cross-bay, at-release, and later-entry recoveries. Estimated effort: **0.5–1 day**. Probability of finding at least one missed recovery: **35–50%**. Expected upside if positive: **medium to high**, because it directly identifies a missing Z1 move and its required representation.

10. **Evidence that would convince us the assumption is actually true**

    Zero recoveries over all tardy blocks from a representative set of instances after exhaustive on-time entry enumeration, every fitting bay/orientation, grid step 1 or an equivalent complete placement representation, and exact full validation. A proof that only event boundaries need testing would strengthen the result.

---

## A2. Bounding-box corner candidates are an adequate representation of useful placements

1. **Statement**

   Across construction, reinsertion, restart, and CP-SAT repair, useful placements are assumed to be represented well enough by Cartesian products of bounding-box edges/corners, followed by a small rank cap.

2. **Why this assumption exists**

   Full irregular-polygon placement is too expensive to enumerate inside a wall-clock search. Bounding-box contacts provide a small deterministic set, integrate cleanly with the baseline, and made compiled candidate generation possible.

3. **Historical motivation**

   The representation survived every solver generation. Later versions optimized it through NumPy ranking, memoization, `fastcand`, virtual scans, and C batch scans rather than replacing it. Current engine calls cap the ranked set at 16; CP-SAT and cross-bay experiments use still smaller restricted sets.

4. **Evidence supporting it**

   The representation produced all board and full-40 improvements through v39. Exact-geometry overlap checks reject invalid candidates, and compiled generation is decision-equivalent to its Python predecessor. Restricted CP-SAT repair usually found little marginal improvement. A broad set of naive geometry and local-repair variants failed to beat the mature engine.

5. **Evidence contradicting it**

   [peak_repack.py](research/peak_repack.py) found static exact-polygon packings for 49/50 sampled peak windows, including after engine convergence. That is direct evidence that the incumbent corner-based layout does not consume all geometric headroom. The 0/50 conversion test does not close this gap because it changes window positions but retimes only the target block and leaves all neighbor times fixed. The cross-bay CP-SAT “optimality” result is exact only over baseline-generated candidates capped per bay, not over all integer placements.

6. **Related experiments already performed**

   - Candidate cap and ranking changes through v15–v39.
   - [p4_geometry.py](research/p4_geometry.py): quantified fill and concavity.
   - [peak_repack.py](research/peak_repack.py): 49/50 static successes.
   - [repack_convert.py](research/repack_convert.py): 0/50 restricted direct conversions.
   - [cpsat_repair.py](archive/submissions/submission_v39/cpsat_repair.py): restricted within-bay exact model.
   - [xbay_repair.py](dev/xbay_repair.py): restricted cross-bay exact model.

7. **Confidence level**

   **Moderate-to-high** that the representation is incomplete in a practically relevant sense; **low** confidence that richer placement alone is enough, because crane feasibility is the dominant conversion obstacle observed so far.

8. **Candidate algorithms if the assumption is false**

   If useful solutions require non-corner placements, no-fit-polygon contacts, raster/grid candidates, or learned conflict-directed candidate generation become plausible. If position and time must move together, a joint placement-and-retiming large neighborhood is the relevant algorithm; geometry-only repacking is not.

9. **Cheapest falsification experiment**

   Select 3–5 windows that were statically repackable but failed conversion. Jointly optimize all window placements and entry times, using grid-1 or no-fit-polygon contacts and exact pairwise crane constraints, while freezing only the exterior. Compare against an otherwise identical corner-candidate model. Estimated effort: **2–4 days**. Probability of at least one valid improvement: **15–30%**. Expected upside if positive: **high**, because it falsifies the one representation unchanged across the solver lineage.

10. **Evidence that would convince us the assumption is actually true**

    On multiple representative peak windows, a richer placement model must prove no better full-feasible schedule than the capped corner model, with the same jointly optimized timing and exterior conditions. Static packing failures or a restricted-candidate optimum are not sufficient.

---

## A3. The assignment axis is closed

1. **Statement**

   The project repeatedly concludes that one-shot bay assignment is inferior to reactive free search and that local cross-bay optimization has exhausted meaningful assignment headroom.

2. **Why this assumption exists**

   Several load-, area-, interval-, and tardiness-proxy assignments lost to the baseline-derived free search. Cross-bay CP-SAT also returned the incumbent on a dense instance. This made further assignment work appear lower value than engine depth.

3. **Historical motivation**

   Assignment has been explored through preferred-bay starts, balanced starts, a Gurobi conflict model, temporal-congestion CP-SAT, true-tardiness coordinate descent, assignment restarts, rebalance relocations/swaps, and cross-bay window repair. Repeated failures led the final report to call the axis closed “across four objectives.”

4. **Evidence supporting it**

   Simple preferred, balanced, peak-shaving, mandatory-presence, and 1-D schedule surrogates generally lose to the free baseline plus engine on selected dense cases. The honest free-search comparator corrected an earlier strawman comparison. On prob_38, a restricted 24-block cross-bay CP-SAT model returned zero relocations and reported optimality over its candidate model.

5. **Evidence contradicting it**

   The evidence does not cover the global crane-aware assignment problem:

   - Most assignment studies use 6–7 selected instances, not all 40.
   - “True tardiness” assignment is coordinate descent around a 1-D area list schedule, not an exact global assignment model.
   - The cross-bay CP-SAT proof covers one/few windows, selected bays, frozen exterior blocks, and capped placement candidates.
   - Disabling Gurobi from v8 to v9 worsened board P6 by 8.6% while other cells tied, which is evidence that an assignment model can matter.
   - The production MIP itself is not faithful to the official preference objective; see A4.

6. **Related experiments already performed**

   - v4 onward: Gurobi conflict-pair assignment hints.
   - v14 and later: balanced assignment restart.
   - [cp_assign.py](research/cp_assign.py): temporal-congestion assignment.
   - [true_tardiness_bench.log](research/solver_logs/true_tardiness_bench.log): free vs surrogate assignments.
   - [construction_grid.csv](research/experiments/construction_grid.csv): multiple assignment rules.
   - [xbay_repair.py](dev/xbay_repair.py): restricted joint cross-bay windows.

7. **Confidence level**

   **High** that “assignment is closed” is too strong. **Low-to-moderate** confidence that a global assignment algorithm will outperform v39 within the contest budget.

8. **Candidate algorithms if the assumption is false**

   If residual tardiness is driven by the initial partition, a decomposition with a crane-aware assignment master and per-bay scheduling subproblems becomes plausible. Benders-like cuts, Lagrangian prices for bay-time congestion, or rolling-horizon assignment-plus-schedule construction are candidates. They are not justified until a stronger assignment oracle beats the free-search partition on a controlled subset.

9. **Cheapest falsification experiment**

   First fix the fidelity defects in the existing assignment MIP conceptually—correct preference penalty, forbid non-fitting bay assignments, and compare the intended MIP assignment against current hints under equal downstream construction and engine budgets. Run a stratified 8-instance gate. Estimated effort: **1–2 days**. Probability of a repeatable win: **20–35%**. Expected upside: **medium**, with high diagnostic value even on failure.

10. **Evidence that would convince us the assumption is actually true**

    Multiple substantially different, objective-faithful assignment models must fail against free search on all 40 instances under equal wall time and identical downstream optimization. At least one test must allow global reassignment rather than a frozen-exterior local window. Even then, the conclusion should be “closed for tested models and budget,” not mathematically closed.

---

## A4. The Phase-1.5 assignment MIP faithfully models its stated objective

1. **Statement**

   The Gurobi phase is treated as a conflict-minimizing approximation to official Z1 + Z2 + Z3 bay assignment.

2. **Why this assumption exists**

   The MIP is intended to provide a globally coherent bay partition that the geometric constructor can realize approximately. Its empirical effects have been interpreted as evidence about the assignment axis.

3. **Historical motivation**

   The phase was introduced in v4, disabled in v9 as an A/B, and retained through v39/v41. Its objective and constraints are nearly unchanged across that lineage.

4. **Evidence supporting it**

   The conflict-pair term and workload-range term point in the intended directions. Warm starts and the full feasibility/objective adoption gate prevent a directly worse realized solution from replacing the incumbent. The v8/v9 board comparison suggests the phase sometimes contributes useful structure.

5. **Evidence contradicting it**

   In [archive/submissions/submission_v39/myalgorithm.py](archive/submissions/submission_v39/myalgorithm.py), the official Z3 penalty is computed elsewhere as `max(preference) - chosen_preference`, but the MIP minimizes `chosen_preference` directly. Since larger preference is better, this term has the wrong sign. The MIP also has no block-to-bay fit constraints. Its hint application can fail or fall back when the selected bay is geometrically impossible, so the optimized partition is not necessarily the realized partition.

6. **Related experiments already performed**

   - v8 Gurobi-on versus v9 Gurobi-off board A/B.
   - Phase-1.5 hint adoption in every later version.
   - v40 Xpress tiebreak work, which validates that local commercial-MIP testing is now possible but targets a different phase.

7. **Confidence level**

   **High** that the stated proxy is implemented incorrectly and that historical MIP results cannot be cleanly interpreted as tests of the intended assignment objective.

8. **Candidate algorithms if the assumption is false**

   If a corrected proxy produces better realizable partitions, the existing conflict MIP remains plausible with fit masks, correct Z3 penalties, and perhaps realization-aware capacity constraints. If corrections do not help, more elaborate assignment MIPs lose priority.

9. **Cheapest falsification experiment**

   Compare three hint sets without changing any other pipeline component: current MIP, corrected Z3 only, and corrected Z3 plus fit constraints. Measure MIP objective, percentage of hints realized, post-hint full objective, and post-engine objective on 6–8 instances. Estimated effort: **0.5–1.5 days**. Probability of changing assignments materially: **high**; probability of improving final objective: **20–40%**. Expected upside: **medium**.

10. **Evidence that would convince us the assumption is actually true**

    A derivation showing equivalence between the minimized MIP preference term and official Z3, plus proof that every selected assignment is geometrically realizable. The current source contradicts both requirements, so this assumption cannot presently be defended.

---

## A5. Aggregate footprint area is an adequate certificate of capacity and reassignment recoverability

1. **Statement**

   The project states that only prob_27 and prob_38 are “truly area-infeasible,” while 96% of preference-pinned overload is recoverable by reassignment.

2. **Why this assumption exists**

   A mandatory-presence area curve is a cheap lower bound. Separating certified aggregate overload from preference-induced overload helps decide whether assignment or geometry/crane constraints deserve attention.

3. **Historical motivation**

   [p2b_capacity.py](research/p2b_capacity.py) pools mandatory footprint demand across total bay area and compares it with preference-pinned per-bay demand. Its aggregate result was elevated from a relaxation diagnostic to a statement about physical feasibility.

4. **Evidence supporting it**

   If mandatory footprint area exceeds total bay area at a time, zero tardiness is impossible under any assignment. Therefore prob_27 and prob_38 are correctly certified infeasible by this particular lower bound. The large preference-versus-global gap does show that preference pinning can create artificial aggregate overload.

5. **Evidence contradicting it**

   The converse is invalid. Global area below total area does not imply a feasible partition because blocks are indivisible, bays differ in dimensions, some blocks do not fit some bays, polygons do not tile perfectly, layers differ, and crane reachability imposes additional constraints. The reported 96% is a difference between two fractional area-time excess integrals, not a constructive legal reassignment.

6. **Related experiments already performed**

   - [p2b_capacity.py](research/p2b_capacity.py) and [capacity_test.csv](research/statistics/capacity_test.csv).
   - Preferred, balanced, and peak-shaving assignment constructors.
   - Exact-polygon static peak repacking.
   - Cross-bay relocation and CP-SAT windows.

7. **Confidence level**

   **High** that the interpretation is too strong. The lower-bound calculation itself remains valid.

8. **Candidate algorithms if the assumption is false**

   If indivisible bay-specific capacity is the missing constraint, a time-indexed multiple-knapsack or cumulative assignment relaxation with fit masks becomes plausible. If the strengthened relaxation is still loose, geometry/crane-aware cuts or per-bay subproblem feedback become plausible.

9. **Cheapest falsification experiment**

   Add only indivisible assignment and fit masks to the mandatory-presence capacity model, without geometry. Test whether instances currently labelled “reassignment-fixable” remain feasible at every critical interval. Estimated effort: **1–2 days**. Probability of tightening at least some classifications: **50–70%**. Expected direct solver upside: **low-to-medium**; expected research value: **high**.

10. **Evidence that would convince us the assumption is actually true**

    Constructive assignments satisfying bay-specific fit and mandatory-capacity constraints for every critical interval, followed by exact geometric/crane schedules with zero tardiness. Aggregate area alone can never provide the converse certificate.

---

## A6. A keep-best phase cannot hurt the full pipeline

1. **Statement**

   New phases are repeatedly described as monotone because their candidate is adopted only after a strict full-objective improvement.

2. **Why this assumption exists**

   Full feasibility and strict improvement gates protect the incumbent state. This is a sound local safety mechanism and made aggressive experiments operationally safe.

3. **Historical motivation**

   Gurobi hints, restart variants, CP-SAT repair, cross-bay repair, tiebreak MIPs, and the v41 stabilizer all use keep-best logic. Reports often extend local candidate monotonicity to expectations about the whole solver.

4. **Evidence supporting it**

   Conditional on an already computed incumbent and free leftover time, a rejected candidate cannot corrupt that incumbent. The best-state tracker also prevents accepted-but-later-worsened engine states from being returned.

5. **Evidence contradicting it**

   Reserved time is not free. A gated tail phase shortens Phase 4 or changes how many restarts are reached, which changes the incumbent supplied to the gate. Regressions from v11, v13 on P6, v31 on P6, v40, and v41 all exhibit this mechanism. The completed v41 full-40 file shows **3 wins, 27 ties, 10 losses, mean +3.55% worse** than v39 despite keep-best within the stabilizer.

6. **Related experiments already performed**

   - v11 fixed engine reserve: regression.
   - v13 CP-SAT reserve: P5 gain, P6 regression.
   - v31 cross-bay reserve: modest wins and P6 loss.
   - v40 tiebreak reserve: 2W/32T/6L at 15 seconds; wash at 5 seconds.
   - [full40_v41_300.json](dev/full40_v41_300.json): 3W/27T/10L versus [full40_v39_300.json](dev/full40_v39_300.json).

7. **Confidence level**

   **High** that local keep-best does not imply pipeline monotonicity under a shared wall-clock budget.

8. **Candidate algorithms if the assumption is false**

   If phase opportunity cost dominates, adaptive budget allocation, interruptible phases, or portfolio scheduling based on marginal improvement rate become plausible. Any such controller must compare against the counterfactual incumbent the displaced phase would have produced.

9. **Cheapest falsification experiment**

   For any proposed tail phase, run paired wall-clock tests with identical total budget and seeds: phase off versus phase on with reserve. Also log the incumbent at the exact reserve boundary. Estimated effort: **hours per phase plus runtime**. Probability of detecting a reserve cost on at least some instances: **high**. Expected upside: prevention of recurrent regressions rather than a direct score gain.

10. **Evidence that would convince us the assumption is actually true**

    The phase must run only in measured natural idle time, or paired full-pipeline tests must show zero losses across repeated seeds and representative budgets. An adoption gate alone is insufficient.

---

## A7. More kernel throughput monotonically produces a better solution because the search is descent-limited

1. **Statement**

   The v15–v39 lineage increasingly treats placement throughput as the main remaining lever: faster exact kernels should permit more improving moves and therefore improve quality.

2. **Why this assumption exists**

   Profiling showed geometry and slot search dominating runtime. v20, v21, v28, v34, v35, and v36 converted large hot paths to faster compiled or batched implementations, often with board or full-40 gains.

3. **Historical motivation**

   Earlier fixed-iteration convergence tests flattened quickly, while wall-clock runs remained sensitive. This was interpreted as descent being valuable but starved, motivating successively deeper scans.

4. **Evidence supporting it**

   v20 produced major board gains. v36 beat v35 on the full 40 at 300 seconds with 10W/30T/0L and mean −4.92%. With plateau logic disabled, faster v16/v17 variants improved dense instances. C kernels removed real overhead and several decision-equivalence tests passed.

5. **Evidence contradicting it**

   Search is path- and budget-coupled, not a fixed sequence of improving moves. Speed changes which restart or shake is reached and how wall-clock slices interleave. Faster versions have produced regressions and non-reproducible cells. Plateau-yield can make a faster engine stop earlier and hand time to a weaker phase. The current v42 convergence investigation is incomplete: only prob_26 is flat, prob_38/prob_40 are pending, and both profilers were acknowledged as broken. Inspection confirms [profile_phase4.py](dev/profile_phase4.py) wraps the whole Phase 4 once rather than individual restarts, while [profile_engine.py](dev/profile_engine.py) logs engine calls rather than internal iterations.

6. **Related experiments already performed**

   - v15–v21 geometry/candidate acceleration.
   - v28 fast slot search; v34 fast candidates; v36 batch scan; v37 memoization.
   - Fixed-outer convergence tests on prob_31/prob_38 and the incomplete v42 investigation.
   - [profile_38.log](dev/results/profile_38.log) and later C-kernel profiles.

7. **Confidence level**

   **Moderate** that throughput remains useful; **high** that monotonic quality and a universal “descent-limited” diagnosis are unsupported.

8. **Candidate algorithms if the assumption is false**

   If trajectory selection rather than raw move count limits quality, deterministic work units, explicit basin portfolios, or marginal-gain-based phase scheduling become plausible. If the main engine truly converges but restarts do not, representation and seed diversity—not another hot-loop optimization—become the relevant axis.

9. **Cheapest falsification experiment**

   Repair instrumentation at the actual inner-loop/restart boundaries, then compare matched deterministic work-count runs and matched wall-clock runs on prob_26, prob_38, and prob_40. Record objective after every sweep and restart. Estimated effort: **0.5–1 day plus runtime**. Probability of showing regime-dependent rather than monotone speed effects: **60–80%**. Expected upside: **medium**, mainly by preventing misallocated engineering effort.

10. **Evidence that would convince us the assumption is actually true**

    Across representative instances, the faster implementation must be decision-equivalent per work unit and weakly dominate under matched wall time across repeated runs, with additional completed moves explaining the gain. Flat fixed-outer results on one instance are not enough.

---

## A8. Construction-order results from the research harness transfer to the production Phase-4 portfolio

1. **Statement**

   The project treats `schedule_first` as a validated keep-best seed whose 11.17% aggregate Z1 reduction should transfer to the shipped solver.

2. **Why this assumption exists**

   Controlled full-40 seed experiments found that the best of EDD, `schedule_first`, and release order beat EDD on 26 instances with no losses by definition of keep-best. This is one of the broadest positive research results.

3. **Historical motivation**

   Early experiments showed construction gaps often collapse after reinsertion, but basin studies found some order effects survive. v27 added `schedule_first` and release rebuilds late in Phase 4.

4. **Evidence supporting it**

   [full40_seed_validation.csv](research/experiments/full40_seed_validation.csv) reports 26 wins, 14 ties, 0 losses for the oracle best seed versus EDD and an 11.17% aggregate Z1 reduction. `schedule_first` wins 19 cells and release wins 7. Smaller basin tests also contain persistent gains.

5. **Evidence contradicting it**

   The harness is not the official constructor despite claiming that ordering/assignment are the only differences. [pack.py](research/pack.py) caps candidates at 20, uses custom slot enumeration for non-ASAP modes, and applies an assignment-preserving custom repair. The full-40 test uses v26 with fixed short engine settings, not the current wall-shaped pipeline. v27 implements a different constructor, places the order seeds after expensive earlier restarts, and its own log says local runs often never reach them. The v27 board result is confounded by an organizer-side P3 instance change, and v28 was built from v24, dropping the order seeds from the later lineage.

6. **Related experiments already performed**

   - [construction_grid.csv](research/experiments/construction_grid.csv).
   - [engine_ab_results.csv](research/solver_logs/engine_ab_results.csv).
   - [basin_and_schedulefirst.csv](research/experiments/basin_and_schedulefirst.csv).
   - [full40_seed_validation.csv](research/experiments/full40_seed_validation.csv).
   - v27 production integration and subsequent lineage drop.

7. **Confidence level**

   **High** that seed potential is real in the research harness. **Moderate-to-high** that production benefit remains unproven.

8. **Candidate algorithms if the assumption is false**

   If the seed works only when given early equal budget, parallel or early portfolio construction becomes plausible. If it works only in the custom harness, the useful mechanism may be its candidate cap, repair, or assignment preservation rather than the nominal order; those components must be isolated before algorithm selection.

9. **Cheapest falsification experiment**

   On v39, compare EDD and `schedule_first` as first-class seeds with identical constructor, engine work count, and wall-clock allocation on a stratified 8-instance set; then gate full-40 only if positive. Estimated effort: **1 day plus runtime**. Probability of a net repeatable gain: **30–50%**. Expected upside: **medium**, potentially several percent on affected cells.

10. **Evidence that would convince us the assumption is actually true**

    A full-40 paired production-pipeline test in which `schedule_first` is actually reached, receives equal budget, uses the same constructor and downstream engine, and improves aggregate objective without reserve-induced regressions. Oracle best-of figures alone do not establish deployable value.

---

## A9. “Optimal” CP-SAT repair results close the corresponding local-search axis

1. **Statement**

   Solver-reported optimality in within-bay or cross-bay CP-SAT windows is repeatedly interpreted as evidence that local repair of any flavor is capped.

2. **Why this assumption exists**

   A valid optimality proof is stronger than heuristic failure. If the exact local model contains all relevant moves, returning the incumbent closes that neighborhood.

3. **Historical motivation**

   Within-bay CP-SAT produced only small marginal gains on converged bases. The cross-bay kill gate reported an optimal 24-block solution with zero relocations on prob_38, leading [METHODS_LOG.md](dev/METHODS_LOG.md) and the final report to generalize from that result.

4. **Evidence supporting it**

   The pairwise model encodes collision, entry, exit, and Stage-5 ordering conditions and passes full-check gates. When OR-Tools reports `OPTIMAL`, it is a genuine proof for the instantiated finite model. The zero-relocation result is therefore strong evidence against that precise window, candidate set, horizon, objective, and frozen exterior.

5. **Evidence contradicting it**

   The model does not contain all local repairs. [xbay_repair.py](dev/xbay_repair.py) selects the most-tardy source bay, a limited number of alternative bays, one selected window, and baseline bounding-box candidates capped across bays. The exterior is frozen. The objective omits Z2 and lets the final gate handle it. Its timing formulation allows `exit >= entry + processing`, not equality. Therefore optimality cannot close richer candidates, different windows, multiple destination bays, exterior blockers, or integrated geometry/timing neighborhoods.

6. **Related experiments already performed**

   - v11/v13/v38 within-bay CP-SAT variants.
   - [cpsat_repair.py](archive/submissions/submission_v39/cpsat_repair.py).
   - [xbay_probe.py](dev/xbay_probe.py) and [xbay_repair.py](dev/xbay_repair.py).
   - Static peak repacking and direct conversion probes.

7. **Confidence level**

   **High** that the optimality claims are valid only for restricted models; **moderate** that nearby richer local models will still have limited payoff.

8. **Candidate algorithms if the assumption is false**

   If richer windows produce improvements, adaptive conflict-closure windows, joint candidate generation, and rolling-horizon CP-SAT become plausible. If only global windows help, repair should give way to construction/decomposition rather than larger arbitrary LNS.

9. **Cheapest falsification experiment**

   On the exact prob_38 base used by the kill gate, rerun 3–5 alternative source windows and double candidate coverage, then add every direct blocker of the selected tardy blocks. Keep the same exact gates and report solver bounds. Estimated effort: **1–3 days**. Probability of a positive move: **10–25%**. Expected upside if positive: **high diagnostic value**, uncertain score value.

10. **Evidence that would convince us the assumption is actually true**

    Repeated zero-gain optimal proofs over a systematically complete family of conflict-closed windows, all relevant bays, and a placement set shown to dominate the production representation. One optimal restricted window is not sufficient.

---

## A10. Full-40 single-run comparisons are reliable evidence of hidden-board improvement

1. **Statement**

   The project uses a single deterministic-seed full-40 run at 300 seconds as the main shipping gate and often treats zero losses there as strong evidence of server safety.

2. **Why this assumption exists**

   The 40 public instances are the broadest available benchmark, full validation is expensive, and `PYTHONHASHSEED=0` removes one source of nondeterminism.

3. **Historical motivation**

   Earlier six-instance and board-driven decisions repeatedly failed to transfer. The project correctly moved toward full-40 gates in v36–v41, but the gate is still usually one run per version.

4. **Evidence supporting it**

   Full-40 testing caught v40 and v41 regressions that small spot checks missed. v39 was independently reconfirmed: two runs agreed on 34/40 cells and both showed a strong aggregate advantage over v36. This is materially better evidence than cherry-picked dense cases.

5. **Evidence contradicting it**

   The two v39 runs differed in win/tie/loss counts and mean gain, demonstrating residual wall-clock variance despite a fixed hash seed. The public 40 have been repeatedly used for hypothesis formation and version gating, so they are no longer unbiased holdouts. The board has six different instances, and organizer-side replacement of P3 invalidated an earlier trajectory of causal interpretation.

6. **Related experiments already performed**

   - v36, v38, v39, v40, and v41 full-40 files in `dev/`.
   - Independent v39 confirmation.
   - Historical six-cell board submissions.
   - Determinism checks and the identical-v22 rerun that exposed the changed P3 instance.

7. **Confidence level**

   **High** that full-40 is necessary and superior to prior gates. **High** that one full-40 run is not a statistical guarantee of hidden-board improvement.

8. **Candidate algorithms if the assumption is false**

   This assumption does not directly select an optimization algorithm. It makes repeated-seed racing, paired work-count evaluation, and protected development holdouts plausible as the evaluation architecture required before selecting algorithms.

9. **Cheapest falsification experiment**

   Repeat v39 versus any challenger on a stratified 10-instance subset with 3 seeds/runs, then bootstrap paired deltas and estimate sign stability. Estimated effort: **script-hours plus compute**, little implementation. Probability of exposing unstable cells: **high**. Expected upside: fewer false-positive versions.

10. **Evidence that would convince us the assumption is actually true**

    Near-zero paired variance across repeated runs, stable rankings under different machines/budgets, and successful prediction of untouched holdout or board instances over several versions. The current record does not meet that standard.
