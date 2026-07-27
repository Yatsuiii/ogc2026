# Adversarial review: does the solver-ceiling thesis survive?

## Adversarial verdict

My previous analysis was directionally useful but too optimistic about the practical value of alternative representations.

I established that the current representation omits legal decisions. I did not establish that those omissions explain a material optimality gap.

The repository supports this narrower conclusion:

> The solver is highly optimized within its chosen representation, and several local neighborhoods appear saturated. There is no credible global optimality gap, however, in either direction.

The evidence is consistent with both:

- the solver being within 5% of optimum; and
- the solver being substantially worse than optimum but separated from it by coordinated decisions none of the experiments represent.

---

## 1. Strongest case that each assumption is not limiting

### Complete assignment-tuple state

A complete assignment tuple may be entirely adequate. Every final feasible solution can be expressed by bay, placement, orientation, entry, and exit. Operation order is a serialization detail that could be recovered after optimization. An event-state representation may contain the same information less compactly.

The missing state variables are formally real, but no experiment shows that they improve objective.

### Feasible-only search

Feasible-only search may be appropriate because:

- a strong incumbent must always survive timeout;
- CP-SAT windows already jump directly between coordinated feasible states;
- ejection and ruin-rebuild moves can perform compound changes before final adoption;
- infeasible-first methods may spend most of the budget repairing violations.

The failure of feasible-only search has not been demonstrated.

### Strict descent

Strict descent may be exactly right under the contest budget. LAHC and ILS variants lost because every non-improving move displaced productive descent. Restarts provide basin changes without accepting worse incumbents.

Basin diversity does not prove that crossing an objective barrier is useful; it may only prove that some starting points are worse.

### Small neighborhoods

Physical interactions may genuinely be local:

- bays are independent;
- busy windows are often temporally localized;
- crane obstruction is pairwise for a fixed event sequence;
- the cross-bay CP experiment included as many as 24 blocks;
- larger neighborhoods may add mostly irrelevant blocks and destroy solver tractability.

The 49/50 static repacks show coordinated geometry, but not coordinated objective improvements.

### Fixed-assignment decomposition

This assumption is correct under the checker. Nothing in the adversarial review weakens it.

### Assignment through construction and local realization

Reactive greedy assignment may already approximate the unknown per-bay value function unusually well. It evaluates actual placement and timing while assigning, whereas all alternative masters use weaker abstractions.

The fact that many theoretically cleaner assignment objectives lose could indicate that the greedy assignment is close to the correct answer—not merely that the proxies are poor.

### Bounding-box contact candidates

Useful stable packings often occur at boundaries or contacts. The engine still runs exact polygon/crane checks, so bounding boxes generate candidates rather than define feasibility.

The 49 static repacks do not show that any better crane-feasible schedule needs a non-corner placement. The repacked layouts may be physically unreachable by construction.

### Static packing ranking

AABB overlap is only a ranking feature. It does not prohibit spatial reuse across time. Exact temporal slot evaluation follows.

Using every assigned block to generate contact coordinates may actually enrich the candidate set, even when those blocks are not co-present.

### Placement first, timing second

The empirical case for this decomposition is stronger than I previously admitted:

- ASAP beat tested alternative slot rules;
- global fixed-layout retiming became marginal on a stronger incumbent;
- joint local CP-SAT placement/timing had small marginal value;
- geometry-only repacking did not convert.

These results do not prove separability, but several independent tests failed to expose a large coupling benefit.

### Exact processing duration

Longer residence is legal but usually undesirable:

- it weakly increases occupancy;
- it can only maintain or increase exit time;
- it creates more collision and crane interactions;
- it never directly improves the objective.

Its only possible value is entering before a later obstruction and waiting for an accessible exit. That may be rare.

The CP-SAT repair models already allow `exit >= entry + processing`. Their limited gains are weak evidence that extra residence is not a major missing lever, though nobody measured how often CP used it.

### Release-plus-exit timing candidates

The set is mathematically incomplete, but the omitted times may be practically irrelevant. Most opportunities become available when an existing block leaves. Shifted events such as `other_exit - processing` require entering while the blocker is still present, which may usually fail the entry or collision checks.

Unrestricted-time CP windows finding little marginal gain supports this defense locally.

### Block-ID ordering at equal timestamps

Alternative within-time orders may rarely matter because:

- the solver can separate conflicting operations by one time unit;
- simultaneous entries that obstruct each other are uncommon in accepted incumbents;
- the objective cost of a one-unit shift may be zero when slack exists;
- CP-SAT faithfully models the solver’s block-ID serialization.

The assumption is not generally valid, but its objective impact may be negligible.

### Crane as feasibility filter

For fixed placements and event times, crane feasibility is exactly a collection of pairwise obstruction predicates plus event replay. An explicit crane-centric model may only re-encode the same predicates with substantially more variables.

A rejection oracle can be enough if candidate generation already proposes good physical configurations.

### Shared decoder across restarts

A single decoder may be a strength if its inductive bias matches the physics. Multiple orders and assignments passed through the same decoder still produce meaningful basin diversity.

Representation diversity is not automatically useful; it may mostly create weaker solutions.

### Restricted CP optimality as evidence

Although it cannot close a family, local optimality in the most tardy window is still meaningful. If large easy gains existed near the incumbent, a 12–24 block joint model with variable times and placements should plausibly find some of them.

Repeated zero or marginal gains across related local models are cumulative evidence, even if not proof.

### Area/conflict proxies

These proxies may fail precisely because the incumbent is crane-limited rather than capacity-limited. Their looseness does not imply a better feasible schedule exists.

A very low area lower bound establishes theoretical room in a relaxation, not practical room in the original problem.

### Throughput as the remaining limitation

Throughput repeatedly produced real improvements. The cleanest interpretation may be that the representation is adequate and the solver simply cannot complete enough descent within the limit.

The latest board comparison supports this partially: a substantial P4 gain was obtained without a new formulation, although P5 regressed.

---

## 2. Why every unexplored family might fail

### Event/configuration-transition formulations

The number of configurations is enormous: resident set, placement of every resident block, processing age, and operation sequence. Absolute interval variables may be a far more compact encoding of the same decisions.

An event-state formulation could spend all its effort rediscovering schedules the current insertion method constructs cheaply.

### Precedence-based crane scheduling

Precedence depends on placement, orientation, and which blocks are concurrently present. The graph is therefore endogenous rather than fixed.

A precedence formulation may become a dense disjunctive model with weak propagation and extreme symmetry.

### Logic-based Benders decomposition

The per-bay value function \(F_j(S_j)\) is highly nonconvex. Small changes in \(S_j\) can change geometry, crane order, and tardiness discontinuously.

Subproblem feedback may produce weak no-good cuts that exclude only one assignment at a time. The master could thrash among partitions without learning useful structure.

### True schedule-first decomposition

The geometry experiments already show the problem: area-feasible schedules are often not crane-realizable. A schedule master could generate a long sequence of physically impossible schedules, each requiring weak or highly specific cuts.

The existing “schedule-first” gains do not validate this family because it only generates an order.

### Branch-and-price or set partitioning

Pricing a new column means solving a per-bay packing-and-crane scheduling problem—the hardest part of the original problem. The column space is enormous, and the restricted master may have weak bounds.

The decomposition is exact conceptually but may offer no computational leverage.

### Global mode-and-interval CP/MIP

Candidate-mode counts grow as blocks × bays × orientations × positions. Pairwise candidate interactions grow quadratically again. The local CP models are tractable specifically because they freeze most variables.

A global model may return no useful incumbent or bound within the contest limit.

### Infeasible-first optimization

Crane and collision violations are heterogeneous. A scalar penalty may not provide a useful gradient. Repair may undo the structural change that motivated the infeasible move.

The negative LAHC/ILS evidence is not decisive, but it is consistent with infeasible exploration wasting scarce evaluations.

### Duration-flexible scheduling

Longer residence generally consumes more space-time and can delay other blocks. The theoretical cases where it helps may be too rare to compensate for the enlarged timing search.

---

## 3. Experiment-by-experiment audit

## CP-SAT experiments

### CP-SAT encoding spike

- **Tested:** Whether one selected window can choose among capped placement candidates at fixed incumbent times and still pass the checker.
- **Frozen:** Assignment, every time, exterior placements, exterior schedule, candidate generator.
- **Not tested:** Objective improvement, timing, cross-bay movement, richer placement, arbitrary event order.
- **Justified:** The candidate-conflict encoding can produce grader-feasible choices in the tested case.
- **Overreach:** Calling the later model globally exact because the plumbing validated once.

### Within-bay placement-and-time CP window

- **Tested:** Top-tardy blocks in one bay, typically 12–15 blocks, capped at about six incumbent-plus-corner placements each, with variable entry/exit times.
- **Frozen:** Bay assignment, exterior placements/times, window membership, horizon, block-ID event order.
- **Not tested:** Other windows, richer placements, exterior movement, global assignment, arbitrary event order.
- **Justified:** Marginal value is small for this neighborhood on the tested incumbent.
- **Overreach:** “Per-bay optimization is exhausted” or “local repair of any flavor is capped.”

### CP marginal-value probe

- **Tested:** CP repair after 300 seconds of engine optimization from a trivial serialized base, mainly on prob_38.
- **Frozen:** The resulting engine assignment and all variables outside selected repair windows.
- **Not tested:** The production incumbent distribution, other dense instances, alternative windows.
- **Justified:** About 0.4% marginal value on that specific base, if the reported result is accurate.
- **Overreach:** Calling the base “server-quality” without demonstrating equivalence to the server pipeline.

### CP reserve experiments

- **Tested:** Full pipelines where CP receives reserved tail time.
- **Frozen:** Nothing operationally; reserve changes Phase-4 opportunity.
- **Not tested:** CP’s direct marginal value under free leftover time.
- **Justified:** The complete pipeline package can win or lose depending on reserve size.
- **Overreach:** Attributing the full delta solely to CP quality.

The 300-second full-40 result for the small reserve is real pipeline evidence, but it is not a clean neighborhood experiment.

### Cross-bay CP-SAT window

- **Tested:** Selected blocks from the most-tardy source bay and usually one least-loaded destination, with capped candidates and frozen exterior; one documented window reached 24 blocks.
- **Frozen:** Other bays, most blocks, exterior placement/time, candidate set, source/destination choice.
- **Not tested:** Global reassignment, alternative destination bays, conflict-closed windows, full-grid placement.
- **Justified:** The incumbent is optimal for that finite model if the solver reported optimality.
- **Overreach:** “Cross-bay coupling is exhausted” or “all crane-feasible local geometry is harvested.”

### Bounding-box per-bay CP model

- **Tested:** A 3-D disjunctive model using rectangular bounding boxes and exact-duration intervals.
- **Frozen:** Bay assignment; real polygons are replaced by boxes.
- **Not tested:** Exact polygon nesting, true crane predicates, legal arbitrary event order.
- **Justified:** Performance of a conservative rectangular approximation.
- **Overreach:** Calling it exact per-bay optimization.

The warm-start script also does not full-check reconstructed solutions. A CP hint is not a guarantee that the engine incumbent is feasible in the rectangular model.

### Fixed-layout CP timing

- **Tested:** Per-bay entry-time optimization for fixed assignment, position, and orientation, with exact duration and pairwise crane constraints.
- **Frozen:** Assignment, geometry, duration equality, event tie semantics.
- **Not tested:** Joint placement/timing, longer residence, arbitrary same-time order.
- **Justified:** Any rebuilt, full-check-feasible improvement is a valid timing improvement.
- **Overreach:** Large early gains were generalized before recognizing that the underlying engine incumbent was under-optimized. Later “near zero” claims lack a broad raw result set.

### Rolling-horizon CP construction

- **Tested:** No recorded result was found.
- **Frozen by design:** Earlier windows after commitment; release-order batching; capped corner candidates.
- **Not tested:** Anything empirically.
- **Justified:** It is a prototype design.
- **Overreach:** Counting it as either a failed or supported family.

### Resource lower-bound CP

- **Tested:** A cumulative-area relaxation for a cached fixed assignment.
- **Frozen:** Assignment and footprint-demand abstraction.
- **Not tested:** Free assignment, geometry, crane reachability.
- **Justified:** Its solver bound is a valid lower bound for that relaxation.
- **Overreach:** The documented free-assignment mode is not implemented; `ASSIGN` changes the label but not the model.

## Assignment experiments

### Trivial versus balanced assignment

- **Tested:** Engine behavior from two globally serialized bases, one mostly bay 0 and one balanced.
- **Frozen:** Construction style and engine budget.
- **Not tested:** Baseline-quality assignment or global assignment optimization.
- **Justified:** A poor initial partition can persist through the engine.
- **Overreach:** “Assignment changes final Z1 by 14–69%” as evidence that balanced assignment beats the real baseline.

The repository later corrected this strawman.

### Honest assignment probe

- **Tested:** Baseline partition versus a few deterministic load/count rules, realized through `_assignment_start`, followed by short equal engine budgets.
- **Frozen:** Order, realization method, decoder, engine settings.
- **Not tested:** Global assignment, alternative realizers, long-budget convergence.
- **Justified:** These simple rules lose to the baseline under this pipeline.
- **Overreach:** “Assignment-by-construction is closed.”

### Temporal-congestion CP assignment

- **Tested:** Min-max footprint utilization over fixed earliest or mandatory intervals.
- **Frozen:** Presence windows and area abstraction.
- **Not tested:** Actual tardiness, crane order, placement-dependent conflict.
- **Justified:** This proxy does not reliably improve downstream engine results.
- **Overreach:** Assignment MIP as a family is ineffective.

### “True-tardiness” assignment

- **Tested:** Coordinate descent over assignments scored by an EDD list schedule on a one-dimensional cumulative-area relaxation.
- **Frozen:** Relaxed scheduler, coordinate-move neighborhood, initialization, fixed number of rounds.
- **Not tested:** True physical tardiness or global assignment optimum.
- **Justified:** This particular surrogate loses on 6/7 reported cases.
- **Overreach:** Its name and the conclusion that a true-tardiness assignment has been tested.

### Assignment basin study

- **Tested:** Selected assignments passed through a custom constructor and about three engine outer iterations/short budget.
- **Frozen:** Decoder, order, candidate representation.
- **Not tested:** Full convergence, equal wall time across states, global assignment.
- **Justified:** Initial assignment affects finite-budget outcomes.
- **Overreach:** “Per-partition attractor” and “free best on 9/10” as a global statement. The raw CSV is partial and explicitly short-budget.

### Production conflict MIP

- **Tested:** An assignment proxy penalizing overlapping release windows, load imbalance, and an incorrectly signed preference term.
- **Frozen:** Proxy structure and hint realizer.
- **Not tested:** The intended official Z3 proxy or fit-respecting global assignment.
- **Justified:** Turning the phase off changed one board cell materially.
- **Overreach:** Using this as clean evidence for or against global assignment.

## Schedule-first and ordering experiments

### Construction ordering grid

- **Tested:** Multiple permutations through `research/pack.py`, usually before the mature production engine.
- **Frozen:** Custom capped constructor, ASAP rule, custom repair.
- **Not tested:** Official baseline behavior or equal-budget production integration.
- **Justified:** Order materially changes this constructor’s output.
- **Overreach:** “Only order differs from baseline.” Candidate cap and repair also differ.

### EDD versus release through engine

- **Tested:** Two custom constructions followed by fixed engine work.
- **Frozen:** Assignment policy, constructor, engine representation.
- **Not tested:** Production wall-clock portfolio.
- **Justified:** Some order effects persist after finite engine optimization.
- **Overreach:** Treating the residual as permanent convergence behavior.

### Full-40 seed validation

- **Tested:** EDD, schedule-first, and release each receive their own constructor and approximately 20-second engine run; an oracle picks the best.
- **Frozen:** Custom constructor and three-seed candidate set.
- **Not tested:** Equal total compute versus EDD, reserve opportunity cost, production reachability.
- **Justified:** Given about three times the engine work, oracle seed selection reduces aggregate Z1 by 11.17% in this harness.
- **Overreach:**
  - “0 regressions” is tautological because EDD is included in the minimum.
  - It is not a monotone equal-budget algorithm.
  - It does not demonstrate deployable schedule-first value.

### Production order-seed integration

- **Tested:** Late Phase-4 seeds that often were not reached locally.
- **Frozen:** Earlier restart ordering and shared total budget.
- **Not tested:** Equal-budget early schedule-first.
- **Justified:** Very little; board P3 was confounded by an organizer instance change.
- **Overreach:** Calling schedule-first production-validated.

## Basin and non-monotonic search experiments

### Basin divergence

- **Tested:** Different seeds under limited outer iterations.
- **Frozen:** All move operators and representations.
- **Not tested:** Infinite- or full-budget convergence.
- **Justified:** Finite-budget trajectory depends on the seed.
- **Overreach:** Distinct global basins or proof that the engine cannot eventually merge.

### LAHC on engine moves

- **Tested:** Non-monotonic objective acceptance for the same feasible one-block decoder plus random cross-bay proposals.
- **Frozen:** Feasible-only states, candidate representation, exact-duration earliest-slot timing.
- **Not tested:** Infeasible intermediate states or different state representations.
- **Justified:** LAHC is inferior for this move generator and budget.
- **Overreach:** “Non-monotonic search is dead.”

### Convergence-driven ILS

- **Tested:** One specific descend-then-shake scheduling policy.
- **Frozen:** Shake and decoder design.
- **Not tested:** Other global-search formulations.
- **Justified:** This scheduling policy disrupts productive interleaving.
- **Overreach:** “There is no basin to escape.”

### Outer-iteration convergence

- **Tested:** prob_26 was flat across outer counts; other runs were incomplete.
- **Frozen:** Restart settings and pipeline representation.
- **Not tested:** prob_38/prob_40 completion, internal sweep progress, alternative seeds.
- **Justified:** Additional outer iterations do not help prob_26 under that configuration.
- **Overreach:** Architecture-wide convergence.

The Phase-4 and engine profilers do not instrument individual restarts or iterations as claimed.

## Geometry experiments

### Geometry statistics

- **Tested:** Fill ratio, orientation diversity, layers, and footprint/bay ratios.
- **Frozen:** No optimization occurred.
- **Not tested:** Whether concavity is exploitable under the crane.
- **Justified:** Shapes are frequently concave and multilayer.
- **Overreach:** Inferring optimization headroom from low fill ratio.

### 0/198 on-time probe

- **Tested:** Entry exactly at release, current bay, neighbors frozen, step-2 grid, up to 60 tardy blocks per selected instance.
- **Frozen:** Bay, all other placements and times, target duration, target entry.
- **Not tested:** Later on-time entry, another bay, grid step 1, blocker movement, longer residence.
- **Justified:** No tested at-release placement exists in that sampled neighborhood.
- **Overreach:** “No tardy block is locally recoverable.”

### Peak static repacking

- **Tested:** Greedy full-grid static packing of the target plus blocks co-present at one selected time, with crane ignored.
- **Frozen:** Group selection and chosen time; exterior absent from the packing problem.
- **Not tested:** Crane reachability, timing, exterior interactions, alternative greedy orders beyond two.
- **Justified:** A successful result constructively proves static space exists for those 49 groups.
- **Overreach:** The amount of objective headroom or accessibility of those layouts.

Failures would not prove impossibility because the packer is greedy; successes are valid static evidence.

### Repack conversion

- **Tested:** New positions for the selected group, one target moved to `core_lo`, every other time frozen.
- **Frozen:** Neighbor timing, exterior, assignment, target duration, one greedy repack.
- **Not tested:** Joint retiming, other target times, other operation orders.
- **Justified:** This direct drop-in method failed 50 times.
- **Overreach:**
  - Only 20 failures were explicitly diagnosed as Stage 2.
  - The checker stops at the first failure, so Stage 2 does not prove that later Stage-4/5 failures are absent.
  - It does not close joint geometry/timing.

## Timing experiments

### ASAP versus ALAP/leveling

- **Tested:** Three selectors over the custom harness’s candidate set `{release, exits, due-processing}`.
- **Frozen:** Placement generator, exact duration, construction order, assignment behavior.
- **Not tested:** All integer times, shifted events, joint placement/timing, flexible duration.
- **Justified:** ASAP is best among these tested selectors.
- **Overreach:** ASAP is globally dominant.

### Conservative same-time semantics

- **Tested:** A stricter construction rule that treats same-time entries as already present.
- **Frozen:** Everything else in the greedy decoder.
- **Not tested:** Optimized operation ordering.
- **Justified:** Serialization semantics select different basins.
- **Overreach:** None if described as a seed; it says little about optimal temporal representation.

### CP timing

As above: fixed placement and exact duration. Valid improvements are evidence, but lack of improvement does not close timing jointly with geometry.

## Throughput experiments

### Kernel identity and microbenchmarks

- **Tested:** Whether C and Python primitives produce identical decisions for sampled calls and how much time they save.
- **Frozen:** Candidate sequence and call inputs.
- **Not tested:** Whole-pipeline quality.
- **Justified:** Strong evidence of implementation correctness and local speed.
- **Overreach:** Faster primitives guarantee a better final solution.

### Candidate-cap sweeps

- **Tested:** Fewer candidates versus more engine iterations under fixed wall time.
- **Frozen:** Candidate type and ranking.
- **Not tested:** A different placement representation.
- **Justified:** Cap 8 may win short and lose long; placement quality matters.
- **Overreach:** Cap 16 is a representation-level optimum.

### Full-40 throughput versions

- **Tested:** Complete pipeline packages under wall-clock budgets.
- **Frozen:** Public instances and usually one run.
- **Not tested:** Causal contribution of each speedup when several changes are stacked.
- **Justified:** Some faster packages improve aggregate public performance.
- **Overreach:** All gains are caused by deeper descent rather than changed phase timing.

### Board evidence

The latest clean comparison is:

- P4 improved 4.79%;
- P5 regressed 2.99%;
- P6 improved 0.013%;
- three ties.

This supports trajectory sensitivity, not monotonic throughput quality.

---

## 4. Places my previous analysis overreached

1. I treated legal missing variables as likely material variables. That does not follow.

2. I gave event/configuration formulations too much implied promise. They may be computationally inferior re-encodings.

3. I treated the static-repack/failed-conversion pair as positive evidence for joint optimization. It is equally consistent with the static headroom being permanently crane-inaccessible.

4. I understated the cumulative evidence from many local negative experiments. None is decisive, but independent failures do increase the posterior probability that the incumbent is locally strong.

5. I treated block-ID event ordering as potentially important without measuring simultaneous obstructing operations.

6. I treated flexible residence as promising because it is legal. Legal does not mean useful; longer occupancy is usually harmful.

7. I described the full-40 schedule-first result too favorably. It uses unequal total compute and oracle selection.

8. I relied too much on “assignment remains open.” It is formally open, but many distinct assignment surrogates losing is real negative evidence.

9. I treated the fixed-layout timing evidence as cleaner than it is. One model is approximate, the production integration is broken, and the broad raw results are incomplete.

10. I did not give enough weight to continued success from ordinary throughput. Repeated improvement without representational change is evidence that the current representation remains productive.

---

## 5. Exact implementation failure versus family failure

| Evidence | Exact implementation rejected | Entire family rejected? |
|---|---|---|
| LAHC loses | LAHC over current feasible one-block decoder | No |
| ILS loses | One descend-then-shake schedule | No |
| Balanced assignment loses | That load-balancing rule and realizer | No |
| Congestion CP assignment loses | Fixed-window area-utilization proxy | No |
| “True tardiness” assignment loses | Coordinate descent on area-list-schedule estimate | No |
| CP window returns incumbent | Selected frozen-exterior capped-candidate model | No |
| Cross-bay CP returns incumbent | Selected source/destination/window/candidate model | No |
| CP timing is marginal | Fixed-layout, mostly exact-duration timing | No |
| Static repack conversion fails | One greedy repack plus target-only retiming | No |
| 0/198 probe | At-release, same-bay, frozen-neighbor step-2 insertion | No |
| Cap 8 loses at long budget | Shallower version of current candidate set | No |
| Area lower bound is loose | Area as a faithful physical model | Yes, as an exact model |
| Full static packing ignores crane | Static packing alone | Yes, as a sufficient model |
| Kernel speedup varies | Monotonic speed-to-quality claim | Yes |
| Fixed assignment decomposes | — | This structural family is supported exactly |

Very few experiments disprove an entire algorithmic family. Most reject one implementation.

---

## 6. Answers to the six questions

### Question 1: What suggests the solver might already be within 5%?

The strongest cumulative case is:

1. **Repeated local saturation.** Single-block, ejection, make-room, within-bay CP, and cross-bay CP all find small or zero marginal gains on mature incumbents.

2. **Restricted CP proofs.** They are narrow, but at least one substantial 24-block model proved its incumbent optimal over its candidate space.

3. **Fixed-layout timing is weak on stronger incumbents.** Early large gains disappeared when the base was better optimized.

4. **Simple global assignment models consistently lose.** Free reactive assignment is difficult to beat across area, load, interval, random, and approximate-tardiness objectives.

5. **Static headroom does not convert.** Forty-nine static successes produced zero direct feasible improvements.

6. **Non-monotonic variants lose to descent.** This is consistent with useful improvements being mostly exhausted locally rather than hidden behind shallow objective barriers.

7. **Recent changes trade cells rather than dominate.** A large P4 gain accompanied a P5 regression. This resembles optimization near a mature architecture’s frontier.

8. **No alternative formulation has produced a validated large improvement over a mature incumbent.**

This is meaningful evidence of local strength. It is not a 5% certificate.

### Question 2: What suggests it might be nowhere near optimum?

1. **There is no useful global lower bound.** The repository cannot quantify the optimality gap.

2. **Relaxation gaps are enormous.** They do not prove feasible headroom, but they leave it possible.

3. **Seed and assignment trajectories diverge materially.** Finite-budget outcomes depend strongly on early commitments.

4. **The oracle seed experiment reduces aggregate Z1 by 11.17%.** It uses extra compute, but it demonstrates that the current default seed is not uniformly dominant.

5. **Static coordinated headroom is ubiquitous.** The engine does not produce spatially saturated configurations in the ordinary packing sense.

6. **Exact models search only tiny projections.** No global or even complete per-bay physical model has been solved.

7. **Legal temporal decisions are omitted.** Flexible residence, complete event sets, and operation ordering remain unmeasured.

8. **Recent ordinary engineering still moved a board cell by nearly 5%.** That is not strong evidence of a flat optimum.

9. **Public full-40 tuning is heavily reused.** Local robustness may partly reflect overfitting to the development set.

10. **Several headline negative experiments are weaker than documented.** In particular, 0/198, 0/50, “true tardiness,” exact per-bay CP, and assignment closure were overstated.

This evidence establishes plausible large headroom, not actual large headroom.

### Question 3: What single experiment best discriminates the two worlds?

A **certified end-to-end optimality gap on one representative hard instance**.

Not another heuristic A/B. Not another local repair.

The experiment must produce:

- the current feasible objective;
- a mathematically valid lower bound for the full official problem;
- a certified relative gap.

Interpretation:

- bound within 5% of the incumbent: strong evidence for the near-optimal world;
- a feasible solution more than 10% better: strong evidence for the far world;
- a loose bound and no better solution: inconclusive.

No existing experiment can make this distinction. Local optimality probes cannot substitute for a global bound.

### Question 4: Which one assumption would I bet is fundamentally wrong?

> `{release} ∪ {existing exits}` is a sufficient temporal candidate set.

This is not merely empirically questionable; it is mathematically incomplete. For fixed duration \(p_i\), feasibility can change at shifted events such as `other_exit - p_i` and `other_entry - p_i`.

I would bet that the assumption is false as a statement about the feasible space.

I would not bet that correcting it yields a large objective improvement. That remains untested.

### Question 5: What evidence supports the architecture having reached its ceiling?

I would cite the conjunction, not any single result:

- mature strict descent repeatedly converges locally;
- several seed types lead back to similar-quality solutions;
- fixed-layout timing becomes marginal on strong bases;
- within-bay CP is marginal;
- a substantial cross-bay CP neighborhood is locally optimal;
- single-block recovery finds zero candidates under its tested conditions;
- static repacks fail all direct conversions;
- multiple assignment abstractions lose to reactive free search;
- non-monotonic search over the same move set loses;
- recent additions often exchange wins and losses rather than dominate.

Together, this is a credible case that the current architecture is near its own ceiling.

It is not evidence that this ceiling is within 5% of the global optimum.

### Question 6: What would change my mind?

#### Toward “near global optimum”

I would need one of:

- a certified full-problem lower bound within 5%;
- complete per-bay optimality bounds plus a strong global assignment bound;
- repeated complete conflict-closed window proofs with rich placements, flexible duration, and optimized event order;
- evidence that legal omitted timing decisions are never selected by an unrestricted exact model.

#### Toward “far from optimum”

I would need one of:

- a validated solution more than 10% better on multiple hard instances from a genuinely different formulation;
- repeated feasible gains from event-complete timing or operation-order optimization;
- a joint space–time exact window model consistently beating mature incumbents;
- a global assignment/subproblem model producing partitions with substantially lower validated tardiness;
- a large gap between the incumbent and a lower bound that retains crane-accessibility structure rather than only area.

---

## Final Reviewer #2 assessment

The repository’s central empirical claim should be:

> The solver is strongly locally optimized under a block-centric, feasible-only, exact-duration, capped-contact representation.

It should not claim:

- global or near-global optimality;
- closure of assignment;
- closure of geometry;
- closure of local repair as a family;
- production validation of schedule-first;
- exact per-bay optimization;
- universal descent limitation.

My previous report survives in one respect: the published closure claims are too strong.

It does not survive in another: I gave the unexplored formulations more implied expected value than the evidence warrants. They are open because they were not tested, not because the repository positively indicates they will work.

The honest posterior is therefore:

- **high confidence:** the current architecture is mature and locally strong;
- **moderate confidence:** it is close to its own representational ceiling;
- **low confidence:** that ceiling is close to the global optimum;
- **equally low confidence:** a fundamentally different formulation would beat it within the available computational budget.
