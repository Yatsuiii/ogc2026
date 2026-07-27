# Code-verified research roadmap

## Purpose

This document replaces the project’s prior research roadmap as a decision document. It does not overwrite the older roadmaps, which remain useful historical evidence.

The governing rule is:

> No research direction enters the active roadmap unless its premise is directly visible in executable code.

Experimental results may motivate a falsification test, but they may not be used to silently strengthen an implementation fact. In particular:

- a restricted experiment cannot establish closure of an algorithmic family;
- a keep-best gate cannot establish whole-pipeline safety;
- a legal but unused decision variable does not establish material optimization headroom; and
- a research-harness result does not establish production transfer.

No solver implementation is authorized by this document. Each item is a research gate.

---

## 1. Previous conclusions invalidated by implementation details

### 1.1 The assignment tuple is a complete state representation

**Previous conclusion**

The solution can be represented completely by:

`(bay, x, y, orientation, entry, exit)` for each block.

**Implementation detail**

[`_parse_solution`](archive/submissions/submission_v39/myalgorithm.py#L734) stores those fields, but it discards operation order within a timestamp. [`_build_operations`](archive/submissions/submission_v39/myalgorithm.py#L781) reconstructs the missing order as:

1. EXIT before ENTRY; then
2. ascending block ID within each operation type.

[`check_feasibility`](archive/submissions/submission_v39/utils.py#L1288) replays the supplied list order and does not require block-ID ordering.

**Verdict**

Invalid. The tuple is complete only after imposing the solver’s extra block-ID serialization rule. It is not complete for the official feasible-solution space.

**Roadmap consequence**

Remove any claim that an event/order formulation merely re-encodes a complete current state. Also remove any immediate recommendation for a global event-state rewrite: the code proves one omitted variable—same-time operation order—but does not prove that this omission affects objective quality.

The only justified next step is a targeted operation-order coverage audit.

---

### 1.2 The search is feasible-only

**Previous conclusion**

The solver never leaves the feasible region, so infeasible-first optimization is a fundamentally unexplored alternative.

**Implementation detail**

Ordinary insertions are checked by [`_incr_feasible_insert`](archive/submissions/submission_v39/myalgorithm.py#L1181), but:

- [`_shake`](archive/submissions/submission_v39/myalgorithm.py#L1982) explicitly says its combined result is not guaranteed feasible;
- [`_restart_candidate`](archive/submissions/submission_v39/myalgorithm.py#L2023) repairs an infeasible restart before running the engine; and
- [`_try_eject_chain`](archive/submissions/submission_v39/myalgorithm.py#L2354) traverses partial states after removing blocks.

**Verdict**

Invalid. Accepted incumbents are feasible, but explored intermediate states are not universally feasible.

**Roadmap consequence**

Remove infeasible-first search from the active roadmap. Its claimed novelty depended on a false description of the current search.

---

### 1.3 The search is globally strict-descent

**Previous conclusion**

The solver cannot cross an objective barrier because it accepts only strict improvements.

**Implementation detail**

[`_reinsertion_sweep`](archive/submissions/submission_v39/myalgorithm.py#L1306) accepts only strict improving engine moves. However, Phase 4 can construct a worse or infeasible perturbed state, optimize from it, and compare only the final candidate at [`_phase_restarts`](archive/submissions/submission_v39/myalgorithm.py#L2222).

**Verdict**

Invalid as a whole-solver claim. Strict descent describes local engine moves and incumbent replacement, not every explored trajectory.

**Roadmap consequence**

Remove generic LAHC, simulated-annealing, and barrier-crossing recommendations whose sole premise was that the solver never traverses worse states. A future non-monotonic method would require independent evidence that the existing ruin/rebuild mechanism fails specifically because of its acceptance structure.

---

### 1.4 The architecture is confined to very small neighborhoods

**Previous conclusion**

The solver searches only one-block, two-block, or tiny CP neighborhoods.

**Implementation detail**

The core engine is locally bounded, but [`_shake`](archive/submissions/submission_v39/myalgorithm.py#L1982) removes 12.5% of all blocks by default, and Phase 4 performs complete baseline and assignment reconstruction starts through [`_restart_variant`](archive/submissions/submission_v39/myalgorithm.py#L2191).

**Verdict**

Too strong. The solver is small-neighborhood dominated but contains large ruin and full reconstruction moves.

**Roadmap consequence**

Remove “use a large neighborhood” as a research recommendation by itself. Any proposed neighborhood must be distinguished from the existing 12.5% ruin/recreate and full-rebuild starts by its actual decision domain.

---

### 1.5 Production search fixes bay assignment after construction

**Previous conclusion**

The solver constructs a bay assignment and then primarily optimizes within each bay.

**Implementation detail**

[`_try_place_block`](archive/submissions/submission_v39/myalgorithm.py#L1056) enumerates every bay unless `restrict_bay` is supplied. The ordinary reinsertion call at [`_reinsertion_sweep`](archive/submissions/submission_v39/myalgorithm.py#L1347) is unrestricted. [`_bay_rebalance_pass`](archive/submissions/submission_v39/myalgorithm.py#L2645) additionally performs explicit cross-bay relocation and swaps.

**Verdict**

Invalid.

**Roadmap consequence**

Remove the claim that global assignment is absent. Remove immediate Benders, Lagrangian, or assignment-master research whose premise was a fixed-assignment production architecture.

The conditional mathematical decomposition by fixed assignment remains valid, but it does not establish that a master/subproblem algorithm would beat the existing reactive all-bay search.

---

### 1.6 Placement is committed before timing is considered

**Previous conclusion**

The solver follows a placement-first, timing-second decomposition.

**Implementation detail**

For every candidate placement, [`_scan_classic`](archive/submissions/submission_v39/myalgorithm.py#L942) computes a timing slot before comparing the combined placement score. [`_try_place_block`](archive/submissions/submission_v39/myalgorithm.py#L1056) selects across the resulting placement-time pairs. CP-SAT jointly selects candidate positions and integer times in [`_solve_window`](archive/submissions/submission_v39/cpsat_repair.py#L141).

**Verdict**

Invalid as stated.

The actual restriction is:

> The engine evaluates placement and timing together, but assigns each placement only the earliest feasible time from a restricted event set.

**Roadmap consequence**

Remove generic “joint placement and timing” as a supposedly new family. Retain only controlled audits of the placement candidate domain and timing candidate domain.

---

### 1.7 Exact processing duration is universal

**Previous conclusion**

Every solver path forces `exit = entry + processing`, leaving flexible residence unexplored.

**Implementation detail**

The baseline and engine do force equality in [`_find_earliest_slot`](archive/submissions/submission_v39/baseline_greedy.py#L175). The checker permits `exit-entry >= processing` at [`check_feasibility`](archive/submissions/submission_v39/utils.py#L1126). CP repair uses `exit >= entry + processing` in [`_solve_window`](archive/submissions/submission_v39/cpsat_repair.py#L141).

**Verdict**

Invalid as a solver-family claim. Flexible residence already exists in the CP neighborhood.

**Roadmap consequence**

Remove duration-flexible scheduling as a fundamentally unexplored algorithm family. The only justified research action is to measure whether existing CP solutions ever use positive extra residence and whether doing so contributes to accepted improvements.

---

### 1.8 Release-plus-existing-exit timing is universal

**Previous conclusion**

Every solver version restricts timing to `{release} ∪ {existing exits}`.

**Implementation detail**

The production baseline and engine use exactly that set in [`_find_earliest_slot`](archive/submissions/submission_v39/baseline_greedy.py#L175), and the compiled kernel mirrors it in [`fastslot.c`](dev/fastslot.c#L274). CP-SAT uses unrestricted integer entry and exit variables in [`_solve_window`](archive/submissions/submission_v39/cpsat_repair.py#L141).

**Verdict**

Invalid as a whole-solver claim, but verified for the dominant engine primitive.

**Roadmap consequence**

Retain a timing-domain coverage audit for the engine. Remove the claim that unrestricted timing has never been tested anywhere in the solver.

---

### 1.9 Every restart uses the same decoder

**Previous conclusion**

All diversification is forced through one identical constructive decoder.

**Implementation detail**

Shakes and assignment starts share `_try_place_block`, but [`_legacy_iteration`](archive/submissions/submission_v39/myalgorithm.py#L2076) invokes a separate legacy greedy implementation. Conservative reconstruction also alters slot semantics for the full reconstruction.

**Verdict**

Too strong.

**Roadmap consequence**

Remove decoder diversity as a recommendation based solely on “all starts share one decoder.” New decoder work would need evidence that the existing legacy/current semantic diversity is insufficient in a specific measurable way.

---

### 1.10 CP-SAT optimality closes local repair

**Previous conclusion**

An `OPTIMAL` result from a CP repair means that the corresponding local-search axis is exhausted.

**Implementation detail**

The CP model:

- caps placement candidates in [`_candidates`](archive/submissions/submission_v39/cpsat_repair.py#L38);
- selects one tardiest bay and one top-tardy window in [`_select_window`](archive/submissions/submission_v39/cpsat_repair.py#L212);
- freezes every exterior block; and
- accepts both `OPTIMAL` and `FEASIBLE` in [`_solve_window`](archive/submissions/submission_v39/cpsat_repair.py#L141) without returning solver status to the caller.

The cross-bay prototype adds selected bays and similarly capped candidates in [`_select_window_xbay`](dev/xbay_repair.py#L194).

**Verdict**

Invalid. The implementation proves, at most, optimality in a finite restricted model. Production code does not preserve whether a returned solution was optimal.

**Roadmap consequence**

Remove all “CP closed this axis” statements. Do not immediately enlarge CP windows. First restore status, bound, model-size, and candidate-coverage provenance.

---

### 1.11 Aggregate area establishes reassignment recoverability

**Previous conclusion**

If pooled mandatory area is below total area, overload is recoverable through reassignment.

**Implementation detail**

[`p2b_capacity.curves`](research/p2b_capacity.py#L27) pools orientation-0 footprint area against total bay area. It contains no indivisible assignment, bay-fit, polygon, layer, or crane constraints. Its output correctly uses the qualifier “area-wise.”

**Verdict**

Invalid as a physical recoverability conclusion.

**Roadmap consequence**

Remove dual congestion pricing, time-indexed assignment, and capacity-master recommendations that were justified by the “96% recoverable” number. The pooled-area calculation remains a one-sided infeasibility certificate only when demand exceeds capacity.

---

### 1.12 Phase-1.5 tests the intended assignment objective

**Previous conclusion**

Historical Phase-1.5 results provide evidence about conflict-aware Z1+Z2+Z3 assignment.

**Implementation detail**

The official Z3 calculation is `max(preference)-chosen_preference` in [`_compute_objective_approx`](archive/submissions/submission_v39/myalgorithm.py#L820). The MIP minimizes chosen preference directly in [`_gurobi_bay_assign`](archive/submissions/submission_v39/myalgorithm.py#L1634). Its complete constraint builder at [`_gurobi_add_constraints`](archive/submissions/submission_v39/myalgorithm.py#L1613) has no bay-fit constraints. [`_apply_bay_hints`](archive/submissions/submission_v39/myalgorithm.py#L1732) may realize a different bay from the MIP selection.

**Verdict**

Invalid.

**Roadmap consequence**

Discard historical Phase-1.5 outcomes as evidence for or against the intended assignment proxy. A corrected, isolated fidelity test remains justified because it repairs a directly verified implementation defect.

---

### 1.13 Keep-best makes a phase globally harmless

**Previous conclusion**

A phase that adopts only strict full-objective improvements cannot hurt the solver.

**Implementation detail**

Candidate adoption is strict, but [`_tail_phases`](archive/submissions/submission_v39/myalgorithm.py#L2911) shortens Phase 4 to reserve CP, retiming, and cross-bay time. [`_phase_gurobi`](archive/submissions/submission_v39/myalgorithm.py#L1688) consumes time before the engine even when its result is rejected.

**Verdict**

Invalid for a shared wall-clock pipeline.

**Roadmap consequence**

Retain equal-total-wall-time phase ablations as a mandatory gate. Remove every safety argument based only on local adoption logic.

---

### 1.14 More kernel throughput monotonically improves quality

**Previous conclusion**

Decision-equivalent acceleration necessarily permits more useful descent and therefore weakly improves the final solver.

**Implementation detail**

The source itself acknowledges end-to-end wall-clock coupling near [`_load_compiled_slot`](archive/submissions/submission_v39/myalgorithm.py#L318). Construction deadlines, engine slices, plateau behavior, and the Phase-4 loop at [`_phase_restarts`](archive/submissions/submission_v39/myalgorithm.py#L2222) are time-dependent.

**Verdict**

Invalid as a whole-pipeline guarantee.

**Roadmap consequence**

Remove further kernel optimization from the active research roadmap until corrected instrumentation shows that additional work units—not altered phase trajectories—predict improvement.

---

### 1.15 Existing profiling establishes convergence

**Previous conclusion**

The engine and Phase 4 have been instrumented sufficiently to support a representational-ceiling diagnosis.

**Implementation detail**

- [`measure_convergence.py`](dev/measure_convergence.py#L13) imports `myalgorithm` before changing `OGC_MAX_OUTER`; the module constant is therefore already fixed.
- [`profile_phase4.py`](dev/profile_phase4.py#L24) wraps the entire Phase-4 call once, not each restart.
- [`profile_engine.py`](dev/profile_engine.py#L24) wraps `_engine_phase`, which returns a float, and incorrectly unpacks it as `(best_sol, best_obj)`.

**Verdict**

Invalid.

**Roadmap consequence**

Withdraw every conclusion that depends on those scripts establishing saturation. Correct instrumentation is the first mandatory research task.

---

### 1.16 `schedule_first` is production-validated

**Previous conclusion**

The research-harness result transfers to the current solver and should be treated as a validated production seed.

**Implementation detail**

[`full_validation.py`](research/full_validation.py#L34) uses v26, a custom constructor, cap 20, and fixed engine budget. v27 integrated the seed through [`_order_seed_iteration`](archive/submissions/submission_v27/myalgorithm.py#L2013). The v39 restart dispatcher at [`_restart_variant`](archive/submissions/submission_v39/myalgorithm.py#L2191) contains no order-seed branch.

**Verdict**

Invalid.

**Roadmap consequence**

Remove immediate `schedule_first` deployment and remove the assumption that it is part of the current architecture. A production-equivalent transfer experiment may be reconsidered only after measurement integrity is restored.

---

### 1.17 Fixed-layout CP retiming is an available working phase

**Previous conclusion**

The repository has a working fixed-layout global retimer whose marginal value has been measured.

**Implementation detail**

[`_parse_solution`](archive/submissions/submission_v39/myalgorithm.py#L734) returns assignment keys `entry` and `exit`. [`cp_retime.retime`](archive/submissions/submission_v39/cp_retime.py#L106) reads and writes `entry_time` and `exit_time`. [`_phase_cp_retime`](archive/submissions/submission_v39/myalgorithm.py#L2957) catches the resulting exception and keeps the incumbent. The phase is disabled by default.

**Verdict**

Invalid for the current v39 implementation.

**Roadmap consequence**

Remove CP retiming from all claims about current production coverage. Do not reactivate or repair it as a competition experiment unless a separate research decision gives it priority; the existing historical result cannot validate this code path.

---

### 1.18 Zero recoveries in the on-time probe establish local closure

**Previous conclusion**

No tardy block has a recoverable on-time placement with the rest of the solution fixed.

**Implementation detail**

[`ontime_slot_exists`](research/ontime_probe.py#L44) fixes:

- entry to release;
- exit to release plus processing;
- the current bay;
- every neighboring assignment; and
- a step-2 spatial grid.

**Verdict**

Invalid as a general conclusion.

**Roadmap consequence**

Retain a complete frozen-neighbor coverage oracle, but describe it as a diagnostic of the engine’s omitted timing and candidate domains—not as evidence that assignment is fixed or that placement and timing are sequential.

---

### 1.19 The assignment axis is closed

**Previous conclusion**

The combination of one-shot assignment failures, reactive search, and cross-bay CP establishes that assignment research is exhausted.

**Implementation detail**

The current engine already searches all bays. The “true tardiness” assignment is a coordinate descent over a 1-D cumulative-area estimator in [`assign_true_tardiness`](research/strategies.py#L291). Cross-bay CP covers selected windows and bays only.

**Verdict**

Not established by code. The code neither closes global assignment nor shows that global assignment is absent.

**Roadmap consequence**

Remove “assignment is closed” and remove immediate global-assignment reformulations. The only active assignment item is correction of the existing, demonstrably malformed Phase-1.5 model.

---

### 1.20 A single full-40 run is a reliable shipping gate

**Previous conclusion**

A deterministic-seed full-40 result, especially with zero losses, is strong evidence of hidden-board safety.

**Implementation detail**

[`full40.py`](dev/full40.py#L33) launches one subprocess per instance and writes one observation. It does not set `PYTHONHASHSEED` itself, repeat runs, estimate variance, or preserve a holdout. It runs multiple instances concurrently.

**Verdict**

Not supported by the implementation.

**Roadmap consequence**

Replace single-run shipping evidence with paired replicated evaluation. Continue using all 40 instances descriptively, but stop calling them a holdout.

---

## 2. Assumptions directly verified by code

Only the following implementation facts may support the active roadmap.

### V1. Conditional per-bay decomposition is exact

For a fixed bay assignment:

- physical feasibility is checked independently within each bay;
- Z1 and Z3 are block-separable; and
- only Z2 couples bay loads.

Evidence: [`check_feasibility`](archive/submissions/submission_v39/utils.py#L1141) and its objective computation at [`utils.py`](archive/submissions/submission_v39/utils.py#L1397).

This establishes a mathematical decomposition, not the superiority of any decomposition algorithm.

### V2. The normal reinsertion primitive searches every bay

Evidence: [`_try_place_block`](archive/submissions/submission_v39/myalgorithm.py#L1056) and its unrestricted use in [`_reinsertion_sweep`](archive/submissions/submission_v39/myalgorithm.py#L1347).

### V3. The dominant placement domain is bounding-box edge contacts

Evidence: [`_candidate_positions`](archive/submissions/submission_v39/baseline_greedy.py#L104), [`_gen_candidates`](archive/submissions/submission_v39/myalgorithm.py#L902), and [`fastcand.c`](dev/fastcand.c#L77).

### V4. Engine candidates are capped before timing evaluation

The engine ranks placement candidates using time-blind AABB overlap, top-y, and x/y, then keeps 16 per orientation before running the timing kernel.

Evidence: [`_rank_and_cap_candidates`](archive/submissions/submission_v39/myalgorithm.py#L882).

### V5. The dominant timing kernel uses release plus existing exits

Evidence: [`_find_earliest_slot`](archive/submissions/submission_v39/baseline_greedy.py#L175) and [`fastslot.c`](dev/fastslot.c#L274).

### V6. The engine uses exact processing duration

Evidence: [`_find_earliest_slot`](archive/submissions/submission_v39/baseline_greedy.py#L211).

This is not universal because CP permits longer residence.

### V7. Same-time operation order is fixed by serialization

Evidence: [`_build_operations`](archive/submissions/submission_v39/myalgorithm.py#L781). The official checker permits other within-type orders and replays the supplied list.

### V8. Core engine moves are strict-improving, while restarts may traverse worse or infeasible states

Evidence: [`_reinsertion_sweep`](archive/submissions/submission_v39/myalgorithm.py#L1306), [`_shake`](archive/submissions/submission_v39/myalgorithm.py#L1982), and [`_phase_restarts`](archive/submissions/submission_v39/myalgorithm.py#L2222).

### V9. CP repair is a finite restricted model

It uses capped placements, selected windows, selected bays, and a frozen exterior. Status provenance is discarded in the production path.

Evidence: [`cpsat_repair.py`](archive/submissions/submission_v39/cpsat_repair.py#L38) and [`xbay_repair.py`](dev/xbay_repair.py#L194).

### V10. Phase-1.5 has objective and feasibility-fidelity defects

The preference term has the wrong direction, bay-fit constraints are absent, and realization can differ from the selected MIP bay.

Evidence: [`_gurobi_bay_assign`](archive/submissions/submission_v39/myalgorithm.py#L1634) and [`_apply_bay_hints`](archive/submissions/submission_v39/myalgorithm.py#L1732).

### V11. Phase opportunity cost is real in the implementation

Tail phases reserve time from Phase 4, and Phase-1.5 consumes pre-engine time even when rejected.

Evidence: [`_tail_phases`](archive/submissions/submission_v39/myalgorithm.py#L2911) and [`_phase_gurobi`](archive/submissions/submission_v39/myalgorithm.py#L1688).

### V12. Existing convergence instrumentation is invalid

The defects are deterministic and directly visible in the scripts.

### V13. Current evaluation is single-run and wall-clock coupled

Evidence: [`full40.py`](dev/full40.py#L33).

### V14. The current solver does not contain the v27 order seeds

Evidence: v27 [`_restart_variant`](archive/submissions/submission_v27/myalgorithm.py#L2057) versus v39 [`_restart_variant`](archive/submissions/submission_v39/myalgorithm.py#L2191).

### V15. Current CP retiming is disabled and schema-incompatible

Evidence: [`_phase_cp_retime`](archive/submissions/submission_v39/myalgorithm.py#L2957) and [`cp_retime.retime`](archive/submissions/submission_v39/cp_retime.py#L106).

---

## 3. Replacement research roadmap

The roadmap is ordered by dependency. A later gate must not begin until the earlier gate produces valid evidence.

### Gate 0 — Restore measurement integrity

#### R0.1 Instrument actual work units

**Verified premise**

The existing convergence scripts do not vary or observe the quantities they claim to measure.

**Experiment**

Instrument:

- every `_reinsertion_sweep`;
- every `_engine_phase` outer iteration;
- every `_restart_variant`;
- objective before and after each work unit;
- elapsed time and deterministic work count; and
- which phase consumed the final budget.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Low overhead per run; 3 representative instances at two budgets.

**Kill gate**

The tool is rejected unless:

- changing the requested outer cap changes observed outer counts;
- the sum of recorded phase times reconciles with wall time;
- each Phase-4 restart appears separately; and
- the uninstrumented and instrumented solver return the same result under matched deterministic work limits.

**Permitted conclusion**

Only after this gate may the project discuss convergence, marginal gain per work unit, or phase saturation.

---

#### R0.2 Replace single-run comparisons with paired replicated evaluation

**Verified premise**

`full40.py` records one concurrent wall-clock observation per instance and does not control all randomness internally.

**Experiment**

For baseline and challenger:

- run the same stratified 10 instances;
- use serial or contention-measured execution;
- run at least three paired repetitions;
- record exact environment and phase traces; and
- report paired deltas and sign stability.

**Implementation effort**

0.5 day.

**Runtime cost**

High compute, low engineering.

**Kill gate**

A challenger cannot advance if:

- its aggregate sign is unstable across repetitions;
- any large regression is not reproducible and explained; or
- execution contention differs materially between arms.

**Permitted conclusion**

This gate supports comparative local evidence. It still does not turn the public 40 into an untouched holdout.

---

### Gate 1 — Correct directly verified model-fidelity defects

#### R1.1 Isolate the Phase-1.5 preference sign and fit-mask defects

**Verified premise**

The MIP minimizes the official preference score in the wrong direction and permits block-bay assignments that fail the code’s own bounding-box fit test.

**Experiment**

Compare, under identical total wall time:

1. current Phase-1.5;
2. corrected Z3 direction only; and
3. corrected Z3 plus the existing bay-fit mask.

Record:

- selected MIP assignment;
- number and fraction of selected bays realized;
- objective immediately after hint realization;
- remaining engine work units;
- final paired objective; and
- losses as well as wins.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Eight stratified instances, then full 40 only if the first gate passes.

**Kill gate**

Stop assignment-MIP research if the corrected model:

- produces no reproducible final improvement;
- reduces hint realization;
- or consumes enough engine time to erase its post-hint gain.

**Next action if positive**

Only then test whether a richer assignment objective adds value. Do not jump directly to Benders, Lagrangian pricing, or a new global master.

**Next action if negative**

Remove Phase-1.5 assignment research from the competition roadmap.

---

#### R1.2 Restore CP result provenance

**Verified premise**

Production CP accepts both `FEASIBLE` and `OPTIMAL` but discards status and bound.

**Experiment**

Without changing the CP model, record:

- solver status;
- objective and best bound;
- window blocks;
- frozen-block count;
- candidate count per block;
- selected candidate indices;
- solve time; and
- whether any selected block uses residence longer than processing.

**Implementation effort**

2–4 hours.

**Runtime cost**

Existing CP benchmark set only.

**Kill gate**

No CP result may support a closure claim unless it is `OPTIMAL` with a matching bound for the exact recorded finite model.

**Next action**

Use the provenance data in Gate 3. Do not enlarge windows merely because the old report called the current model optimal.

---

### Gate 2 — Audit the domains the engine demonstrably truncates

#### R2.1 Timing-domain coverage oracle

**Verified premise**

For each placement candidate, the dominant engine tests only release and existing block exits, then returns the first feasible time.

**Experiment**

On captured reinsertion states:

1. remove the target block exactly as the engine does;
2. use the same bays, orientations, and placement candidates as production;
3. compare the production timing result with exhaustive integer entry enumeration over a bounded relevant horizon;
4. initially keep `exit = entry + processing` to isolate timing-event coverage;
5. full-check every claimed improving insertion; and
6. classify missed candidates by which non-production entry time made them feasible or better.

This is an oracle experiment, not a new timing heuristic.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Moderate; sampled states rather than full solver runs.

**Expected information gain**

Very high. It directly measures whether the engine’s verified timing truncation discards improving moves.

**Kill gate**

Stop event-complete engine work if exhaustive timing finds no fully feasible strict improvement over the production slot result across:

- all sampled tardy targets;
- multiple dense and sparse instances; and
- both current-bay and alternate-bay candidates already generated by production.

**Next action if positive**

Derive the smallest sufficient event set from the observed missed times before planning implementation.

**Next action if negative**

Treat the production timing event set as empirically adequate for the tested placement domain. Do not generalize beyond that domain.

---

#### R2.2 Same-time operation-order and incremental-check audit

**Verified premise**

The solver fixes same-type operations to ascending block ID, while the checker permits arbitrary within-type ordering. The incremental checker also uses conservative simultaneous-event conditions.

**Experiment**

For improving candidate insertions rejected at equal timestamps:

1. preserve bay, placement, orientation, entry, and exit;
2. enumerate legal within-type operation orders at affected timestamps;
3. run the official full checker;
4. compare with `_incr_feasible_insert`; and
5. count candidate moves that are rejected by the production serialization/check but feasible under another legal order.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Low to moderate because only timestamps with multiple operations need enumeration.

**Expected information gain**

High for a representation question; direct score probability is unknown.

**Kill gate**

Stop operation-order research if no strict-improving candidate is recovered on a representative captured-state set.

**Next action if positive**

Plan an explicit operation-order representation limited to tied timestamps.

**Next action if negative**

Retain block-ID serialization and remove operation order from the active roadmap.

---

#### R2.3 Candidate-cap attribution audit

**Verified premise**

The engine ranks time-blind bounding-box contacts and discards all but 16 before exact timing evaluation.

**Experiment**

For captured reinsertion states:

1. generate the complete existing bounding-box-contact set;
2. evaluate every candidate with the same exact slot and score code;
3. compare the best full set candidate with the top-16 result;
4. identify whether any strict full-objective improvement lies below rank 16; and
5. record the candidate’s rank and why the current static ranking demoted it.

This differs from another end-to-end cap sweep: it directly measures truncation error at identical search states.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Potentially high per sampled dense state; no full-40 run is required initially.

**Kill gate**

Stop candidate-ranking work if the full existing candidate set produces no additional valid strict improvement across the sampled states.

**Next action if positive**

Only then compare alternative caps or ranking information. Do not begin with no-fit polygons, raster scans, or learned candidates.

**Next action if negative**

Treat cap 16 as empirically adequate inside the existing bounding-box-contact representation.

---

#### R2.4 Complete the frozen-neighbor on-time oracle

**Verified premise**

The published on-time probe tests only release-time, current-bay, step-2 placements.

**Experiment**

For the same probe targets:

- enumerate all bays the target fits;
- enumerate every orientation;
- test production contacts and grid-1 positions separately;
- enumerate every on-time integer entry with exact duration;
- keep every other assignment fixed; and
- full-check each claimed recovery.

Report recoveries separately as:

- timing-only;
- alternate-bay using an already generated production placement;
- grid-only; and
- combinations of those categories.

**Implementation effort**

0.5–1 day.

**Runtime cost**

Moderate and parallelizable.

**Kill gate**

If there are zero recoveries, stop all single-block representation expansion for the tested regime.

**Next action if positive**

Use the recovery classification to select exactly one domain for further study. Do not infer that all event, assignment, or geometry directions are simultaneously promising.

---

### Gate 3 — Reassess restricted CP evidence

This gate begins only after CP provenance is restored.

#### R3.1 Determine what CP actually proved

**Verified premise**

The CP model is restricted by candidate cap, selected window, selected bays, and frozen exterior.

**Experiment**

For every historical “optimal/no move” case, reconstruct and record:

- exact solver status and bound;
- exact candidate set;
- exact selected and frozen blocks;
- timing horizon;
- objective represented in the model; and
- official full objective after extraction.

**Implementation effort**

0.5 day after R1.2.

**Runtime cost**

Existing cases only.

**Kill gate**

If historical cases were merely `FEASIBLE`, withdraw all optimality language and stop using them as closure evidence.

If they were `OPTIMAL`, state only:

> This exact finite model has no better solution.

**Conditional next action**

Only if the model is genuinely optimal and Gate 2 identifies missed candidates or omitted direct blockers should one controlled model expansion be tested. “Use larger CP” is not itself a roadmap item.

---

### Gate 4 — Production-transfer validation

#### R4.1 Re-test `schedule_first` only as a translation question

**Verified premise**

The positive research experiment used a different constructor and engine context, and the current solver does not contain the seed.

**Entry condition**

R0.1 and R0.2 must pass first. This item is not justified merely by the old 26W/14T oracle-best result.

**Experiment**

Use:

- the current production constructor;
- identical candidate, timing, and validation code;
- identical deterministic work allocation;
- equal total wall time; and
- separate reporting for the seed itself and the opportunity cost of adding it to the portfolio.

**Implementation effort**

1 day.

**Runtime cost**

Eight-instance gate, then replicated full 40 only if positive.

**Kill gate**

Remove `schedule_first` permanently from the competition roadmap if it does not produce a reproducible final-pipeline gain under equal total work and wall time.

**Restriction**

Even success validates that seed in the current pipeline. It does not validate schedule-first decomposition as an algorithmic family.

---

### Gate 5 — Phase allocation, only if measurement supports it

#### R5.1 Test phase opportunity cost before designing a controller

**Verified premise**

Phase reservations displace Phase-4 work.

**Entry condition**

Correct traces from R0.1 must show heterogeneous, measurable marginal gain rates across phases.

**Experiment**

For each currently enabled tail phase:

- run phase off versus phase on;
- keep total wall time equal;
- record the incumbent at the exact reserve boundary;
- compare the tail phase’s gain with the displaced Phase-4 counterfactual; and
- replicate unstable cells.

**Kill gate**

If no phase shows a repeatable positive marginal advantage over displaced Phase 4, remove that reserve.

**Conditional next action**

Only repeated heterogeneous marginal rates justify an adaptive allocator. Do not design a controller from phase-local acceptance rates.

---

## 4. Explicitly removed research directions

The following recommendations are no longer active.

| Removed direction | Why it is removed |
|---|---|
| Infeasible-first metaheuristics | The current solver already traverses partial and potentially infeasible restart states. The claimed missing capability was not missing. |
| Generic non-monotonic acceptance or LAHC | The whole solver is not globally strict-descent; ruin/rebuild already crosses worse intermediate states. |
| “Use a larger neighborhood” | The solver already has 12.5% ruin/recreate and full reconstruction starts. Size alone does not distinguish a new method. |
| Immediate Benders or assignment-master decomposition | Reinsertion already searches all bays. Conditional per-bay decomposition is valid, but there is no code evidence that a global master is the missing lever. |
| Lagrangian bay-time prices or dual congestion guidance | Their previous justification relied on an aggregate-area recoverability interpretation that the code does not support. |
| Time-indexed multiple-knapsack assignment based on the 96% figure | The 96% quantity is fractional area-time headroom, not constructive reassignment capacity. |
| Generic joint placement-and-timing LNS | Production already evaluates time for every placement, and CP jointly selects candidates and times. The real restrictions are candidate and time domains. |
| Flexible-duration scheduling as an unexplored family | CP repair already permits longer residence. First measure whether it is used. |
| Global event/configuration-transition rewrite | The code verifies an omitted operation-order variable, not the need for a global event-state formulation. |
| Precedence or crane-centric global reformulation | Crane is represented as exact pairwise feasibility predicates for fixed candidates. No code evidence shows that this representation, rather than candidate coverage, is limiting. |
| No-fit polygons, unrestricted grid search, or learned candidate generation | The code verifies bounding-box-contact restriction but not practical loss. First run the cap and on-time coverage audits. |
| Immediate conflict-closed or larger CP windows | Existing status and bound provenance is missing. First establish what the current finite models proved. |
| More compiled-kernel optimization | Whole-pipeline monotonicity is false and convergence instrumentation is invalid. Throughput work requires corrected work-unit evidence. |
| Immediate adaptive portfolio controller | Opportunity cost is verified, but heterogeneous marginal phase value has not been measured correctly. |
| Immediate production deployment of `schedule_first` | It is absent from v39 and the positive harness used a different constructor and budget shape. |
| CP retiming deployment | The current path is disabled and schema-incompatible. Historical timing results do not validate this implementation. |
| ML-guided ordering or neighborhood selection | No code-verified generalization result supports using the predictor as a decision component. |
| Declaring assignment, geometry, timing, or CP “closed” | The code exposes restricted models and incomplete experiments, not family-level proofs. |
| Treating a single full-40 run as a shipping guarantee | The benchmark is one concurrent wall-clock observation per instance without internal repetition or holdout protection. |

---

## 5. Priority order

| Priority | Research gate | Engineering effort | Directly verified reason |
|---:|---|---:|---|
| 1 | R0.1 Correct work-unit and restart instrumentation | 0.5–1 day | Existing tools are deterministically invalid. |
| 2 | R0.2 Paired replicated evaluation | 0.5 day plus compute | Current gate is single-run and wall-clock coupled. |
| 3 | R1.1 Correct Phase-1.5 sign and fit-mask fidelity | 0.5–1 day | The current mathematical objective and feasible assignment domain are wrong. |
| 4 | R2.1 Timing-domain coverage oracle | 0.5–1 day | The dominant engine tests a strict, directly observable subset of integer times. |
| 5 | R2.2 Same-time order/incremental-check audit | 0.5–1 day | The solver fixes an operation order the checker does not require. |
| 6 | R2.3 Candidate-cap attribution audit | 0.5–1 day | Time-blind ranking discards candidates before exact timing. |
| 7 | R1.2/R3.1 CP provenance and proof audit | 0.5–1 day | Current code discards status and proves only a restricted finite model. |
| 8 | R2.4 Complete frozen-neighbor on-time oracle | 0.5–1 day | The original probe tested only a narrow subset of its stated hypothesis. |
| 9 | R4.1 Production-equivalent `schedule_first` transfer test | 1 day plus compute | The research harness and current implementation differ materially. |
| 10 | R5.1 Equal-time phase opportunity-cost ablations | Hours plus compute | Local keep-best gates do not protect displaced work. |

---

## 6. Decision rules

1. **No family-level conclusion from a restricted model.**

2. **No solver change ships from an oracle result alone.** A positive oracle identifies a missing domain; it does not identify the best implementation.

3. **No keep-best safety claim without equal-total-wall-time comparison.**

4. **No convergence claim without actual inner-work-unit traces.**

5. **No assignment research beyond the corrected Phase-1.5 gate unless that gate produces reproducible downstream value.**

6. **No geometry representation rewrite unless an existing-domain cap audit or complete on-time oracle demonstrates a missed valid improvement.**

7. **No timing representation rewrite unless exhaustive timing over identical placements demonstrates a missed valid improvement.**

8. **No operation-order implementation unless an alternative legal order recovers a strict-improving candidate rejected by current serialization.**

9. **No CP expansion until status, bound, and exact finite model are recorded.**

10. **No shipping decision from one full-40 run.**

---

## 7. Highest-priority conclusion

The code audit does not justify the statement that the current architecture has reached its representational ceiling.

It justifies the narrower statement:

> The solver is highly developed around a bounding-box-contact placement domain, a capped time-blind candidate ranking, and an earliest-slot event kernel. The core search already changes bays, evaluates timing for every placement, and traverses large or infeasible restart states. Current evidence about convergence, assignment closure, production seed transfer, and CP optimality is contaminated by implementation mismatches or invalid instrumentation.

Therefore the first research objective is not another solver family.

It is to determine, with correct instrumentation, whether the three directly verified truncations discard improving moves:

1. timing events;
2. same-time operation order; and
3. placement candidates below the rank cap.

Until one of those audits is positive, no representation rewrite is evidence-driven.

