# OGC 2026 — Research Report: Reverse-Engineering the Benchmark and Hunting a New Z1 Algorithm

Author: research mission, 2026-06-27. Scope: discover a *fundamentally different*
construction algorithm that lowers Z1 (tardiness), not tune the current solver.

All code in `research/`. All numbers reproducible from the scripts named inline.

> **POST-MISSION ENGINEERING (2026-07-03).** After the research proved the *algorithmic*
> axes closed (assignment, geometry, local repair — all with mechanisms), two levers were
> built and validated: **v27** (schedule_first + release order seeds; full-40 26W/14T/0R) and
> **v28** (`_fastslot`, a C port of the engine's slot search: 84% of engine time → C, **0
> mismatches / 470k calls**, full-pipeline byte-identical at fixed workload, **3.3–4× faster**
> → monotone deeper descent). The rank-1 gap is now **throughput + seed portfolio + cadence**,
> not a missing algorithm. See §14.

---

## 1. Executive summary

The benchmark's tardiness is **100% congestion-induced**: every one of the 7,500
blocks has `slack = due − release − proc ≥ 0`, so no block is tardy in isolation —
tardiness emerges only when blocks contend for the same bay's space-time. The
current solver (25 versions) has thoroughly optimized **one paradigm**: EDD-greedy
*bounding-box* construction → reinsertion local search → keep-best restarts.

I stress-tested the construction levers with a controlled, fast, always-feasible
constructor (`research/pack.py`, reusing the shipped compiled geometry). The result
is mostly a **map of dead ends that refine the team's "frontier is tapped"
conclusion with direct evidence** — *plus three positive leads*:

1. **`release` ordering** (build the timeline chronologically) cuts construction Z1
   by a **median 25%** vs EDD across 34 instances (better on 24, worse on 10).
   [decisive engine transfer test: see §6 / §10]
2. A **tight, time-resolved congestion lower bound** on Z1 (mandatory-presence peak)
   — far tighter than the area LB in the methods log — that (a) proves only 2/40
   instances are area-infeasible and (b) yields a *capacity-aware* assignment
   objective genuinely different from the team's shipped pairwise conflict-min MIP.
3. The clean **structural decomposition**: global bay-assignment + *independent*
   per-bay packing-over-time subproblems.

The single most important *negative* result: with all other blocks frozen, **0 of
198 probed tardy blocks (across prob_21/27/38/40) can be made on-time by
repositioning** — even scanning fine, nested, non-bbox positions. Tardiness is
**globally locked**, not locally recoverable, consistent with the cross-bay CP-SAT
optimality proof. So nesting/placement-model changes and local repair are capped;
the leverage is in the **global construction order and the global assignment**.

> **CORRECTION (added after a basin-divergence study, §8b).** An earlier draft claimed
> "construction quality washes out through the engine." That is only true for *similar
> greedy orders on the same assignment partition* (EDD vs release converge). It is FALSE
> in general: (a) different **assignment partitions** reach different engine basins (the
> engine is a *per-partition* attractor, not a global one); (b) a **capacity-aware
> relaxation-first order (`schedule_first`)** carries the advantage through the engine.
>
> **FULL-40 VALIDATION (`experiments/full40_seed_validation.csv`):** keep-best multistart
> over {EDD, schedule_first, release} (engine to convergence, deterministic) vs EDD-seed:
> **26 wins, 14 ties, 0 regressions; mean −32.8% on wins; 11.2% aggregate Z1 reduction;
> zero downside (monotone by keep-best).** schedule_first is the best seed on 19 instances,
> release on 7, EDD on 14. Wins concentrate on the hard dense set (prob_21 −34%, prob_24
> −37%, prob_39 −29%, prob_35 −24%, prob_37 −23%, prob_32 −19%). **This is the strongest
> validatable lever found — the "schedule-first / solve-a-relaxation-first" architecture,
> confirmed across the whole benchmark.**

---

## 3. Reverse-engineered benchmark structure  (Parts 1–4)

Scripts: `p1_dataset.py`, `p2_temporal.py`, `p2b_capacity.py`, `p4_geometry.py`.

- **40 instances, two families.**
  - *Family A (prob_1–20):* `proc ≈ 7`, tight slack (≤5), congestion confined to a
    few short windows (`frac_horizon_busy70` often 0–0.4).
  - *Family B (prob_21–40):* `proc ≈ 11–22`, slack up to 14, congestion pervasive
    (one busy window covering 35–78% of the horizon). **This is the hard set.**
- **Scaling:** n_blocks ∈ {100,150,200,250,300}; n_bays ∈ {2,3,4,5}; blocks-per-bay
  grows with size. `corr(n_blocks, total footprint) = 0.84`.
- **Weights:** `w1 ≫ w3 ≫ w2` always (e.g. 13333 / 150 / 10). For family A,
  `w1 × horizon ≈ 1.5M` is near-constant → the organizers normalized so one maximally
  tardy block costs a fixed budget. *Tardiness dominates lexically; preference (Z3)
  is the soft secondary; load-balance (Z2) is near-irrelevant.*
- **slack ≥ 0 for ALL blocks; ~21% have slack = 0** (zero-flexibility: must enter at
  release, exit at due). All Z1 is congestion. (See §4.)
- **Bay preferences are near-deterministic** (entropy ≈ 0.02, one clear preferred bay
  per block) **but SOFT vs w1**: a tardiness unit costs w1≈13333; moving off-preference
  costs w3≈150. So preference dictates a *natural* assignment that should be treated as
  a cheap-to-break starting point. **0.3% of blocks prefer a bay they don't fit in.**
- **Geometry:** blocks are **highly concave — mean footprint fill ratio 0.59** (88%
  of blocks <0.85). Despite ~8 orientations, **98.7% have only 2 distinct bounding
  boxes** (portrait/landscape) → orientation is effectively binary for bbox packing.
  86% of blocks are multi-layer (drives the crane sweep precedence).

**Geometry vs timing:** after a good assignment the binding constraint is **packing +
crane**, not raw area (only prob_27/38 exceed total area). Timing (release/due) sets
*who must coexist*; geometry sets *whether they fit*.

---

## 4. The physics of tardiness (the key model insight)

Co-present blocks in a bay must have non-overlapping footprints (Stage-4) and
clear vertical crane paths (Stage-2/3, the `j ≥ k` sweep rule). So **at every instant
the present set must be a feasible 2-D packing of the bay**, and multi-layer blocks
additionally impose LIFO-like exit precedence. Tardiness = a block forced to enter
late or stay late because the bay is spatially saturated during its window.

**Tight lower bound (new).** For each block the zero-tardiness *core* is
`[due−proc, release+proc]` — the interval it occupies in *any* on-time schedule.
Summing footprint over blocks whose core covers time `t`, per bay, gives a true LB on
simultaneous demand. Under the preference assignment this peaks at **up to 6.18× bay
capacity (prob_31)**; globally (best possible reassignment) only prob_27 (1.21×) and
prob_38 (1.15×) still exceed total capacity. **96% of the preference assignment's area
overload is reassignment-recoverable.** This LB is much tighter than the methods-log
area-cumulative LB (which was ~60× loose on prob_38) and gives a real Z1 optimality gap.

---

## 5. Conflict graph — are tardy blocks hubs?  (Part 5)

Script: `p5_graph.py`. Conflict edge i~j = same preferred bay AND overlapping
mandatory cores. Metrics: degree, betweenness, k-core, clustering, greedy-modularity
communities.

- **Within an instance, graph centrality barely correlates with tardiness magnitude:**
  mean corr(degree, tard)=0.03, betweenness=0.04, core=0.01, slack=0.07. **Tardy blocks
  are NOT graph hubs** in the magnitude sense.
- **Pooled across instances the binary signal is real:** corr(degree, is_tardy)=0.49,
  corr(core, is_tardy) similar — high-contention blocks are *more likely* tardy, but the
  graph does not say *how* tardy. The conflict graph localizes risk weakly, not magnitude.

## 6. What predicts tardiness?  (Part 6)

Script: `p6_predict.py`. RandomForest on 20 structural + graph features, 5-fold CV,
7,500 blocks (32% tardy at construction).

- **is_tardy is predictable: CV AUC = 0.895.** Top features (impurity + MI + |Pearson|
  agree): **proc (processing time, Pearson +0.39)**, conflict **degree/core (+0.33/+0.35)**,
  due, release, slack (+0.25). Long-processing, high-contention, low-slack blocks are the
  tardiness risks.
- **Tardiness MAGNITUDE is NOT predictable: CV R² = −0.44** (worse than predicting the
  mean). So you can flag *which* blocks are at risk but never *how much* — magnitude is an
  emergent global system property, not a per-block attribute.
- **Algorithmic caveat:** knowing the predictors does NOT yield a better construction rule —
  ordering by the predictors (SPT short-proc-first, area-desc, minslack) is among the WORST
  (§7). Tardiness is decided by the global packing, not by greedily sequencing risky blocks.

## 10. Solver instrumentation + Pareto  (Part 10)

- **Tardiness is Pareto-concentrated: ~15% of blocks carry 80% of total Z1** (mean over the
  39 instances with Z1>0; ~34% of blocks are tardy at all).
- **Recoverability probe (`ontime_probe.py`): 0 of 198 tardy blocks (prob_21/27/38/40) can
  be made on-time by repositioning with all other blocks frozen** — fine grid, exact geometry,
  including nested/non-bbox positions. The contended-window footprint occupancy is already
  ~0.73 (i.e. bbox-overlap nesting is happening incidentally), so the space is genuinely full.
- ⇒ **The search effort is spent where it cannot pay off locally**: the persistent tardy
  blocks are not fixable in isolation; only a *global* re-pack/re-assign could move them, and
  the cross-bay CP-SAT proof says even that is locally optimal. This is the empirical root of
  "descent-limited, basin-convergent."

## 7. Is EDD justified?  (Part 7)

Script: `p7_grid.py` (controlled constructor, 8 orderings × free-search assignment,
all 40 instances, every cell feasible). Reference = EDD.

| ordering | better/worse vs EDD | median Z1 / EDD |
|---|---|---|
| **release** (release_time asc) | **28 / 12** | **0.794** |
| density (due, then foot×proc desc) | 20 / 19 | 0.995 |
| edd_area (due, foot desc) | 20 / 19 | 0.996 |
| critical_ratio (due, slack, foot) | 17 / 22 | 1.114 |
| area_desc (foot desc) | 7 / 33 | 1.812 |
| minslack (slack asc) | 4 / 36 | 2.227 |
| spt (proc asc) | 1 / 39 | 2.484 |

**EDD is well-justified as a robust default** (only `release` clearly beats it, and
only at construction). **`release` is the discovery**: building the timeline
chronologically gives a 21% lower median construction Z1 — but it is **non-monotone**
(huge wins on dense Family-B; large losses on Family-A prob_1/2/8/13 where EDD already
reaches ≈0). Counter-intuitively **minslack/criticality-first is among the WORST** — protecting
low-slack blocks via ordering does not help; the slot search already handles tightness.

## 8. Prototyped construction algorithms + the engine-equalizer result  (Parts 8, 14)

All via `pack.py` (construction Z1) and `engine_ab.py` (construction → engine-final Z1).

- **Assignment rules (vs free tardiness-aware search):** preference-following is
  *catastrophic* (prob_31 Z1 94708 vs 3423); area peak-shave (`peakshave_*`) loses on
  28–30/34. The free greedy's reactive bay choice already captures the assignment signal.
- **Slot timing:** ASAP (earliest) dominates; ALAP worse except prob_38; congestion-
  "level" far worse. Deferring wastes slack and triggers crane cascades.
- **THE decisive result — the engine equalizes construction.** Feeding EDD vs `release`
  constructions into the reinsertion engine (fixed deterministic budget):
  | inst | EDD con→eng | release con→eng | engine winner |
  |---|---|---|---|
  | prob_38 | 34156 → 5866 | 22340 → **5937** | EDD (+1.2%) |
  | prob_27 | 10823 → 3308 | 10621 → 3447 | EDD (+4%) |
  | prob_31 | 3423 → 1167 | 3036 → **1133** | release (−3%) |
  | prob_21 | 572 → 372 | 438 → **235** | release (−37%) |
  | prob_9 | 622 → 26 | 907 → **1** | release (−96%) |
  | prob_5 | 55 → 0 | 21 → 0 | tie |
  A 35% construction gap (prob_38) collapses to ~1% after the engine. **Construction
  quality largely washes out**; a small, instance-dependent residual remains. This is
  *why* every board-level construction A/B has been a wash/roulette, and it is the core
  reason the current paradigm is near its frontier.
- **Net:** release-seed engine-final wins 3/6 (big: −37%, −96%), loses 2/6 (small:
  +1.2%, +4%). ⇒ as a **keep-best multistart seed** it is monotone and net-positive.

## 8b. Basin-divergence study + the schedule-first win  (added per review)

### The corrected landscape model
```
          bay-assignment PARTITION                construction ORDER
                   |                                      |
                   v                                      v
        selects which engine BASIN  <-- reinsertion converges WITHIN a basin
                   |                          (order only nudges within a partition;
                   v                           a capacity-aware order can still land
        per-bay packing realization            in a better sub-region)
                   |
                   v
              local repair
```
So the engine is a **per-partition attractor**, not a global one. "Construction washes
out" is true only along the ORDER axis on a FIXED partition; it is false along the
PARTITION axis, and false for a relaxation-first order. The architecturally-new pipeline
that wins is **resource-schedule → packing-realization → repair** (schedule_first),
replacing **packing → repair**.

Motivated by the critique that "engine equalizes construction" conflates *strong
attractor* with *construction exhausted*. Two follow-up experiments
(`basin_spread.py`, `strategies.order_schedule_first`), engine run to convergence
(`OGC_MAX_OUTER`, deterministic):

**(a) Vary the ASSIGNMENT partition (the true basin selector), benchmark the 3
master problems through the engine.** Starts: free (EDD/free-search reference),
`minmax_congestion`, `area_overflow`, `interval_coloring`, `random`, `pref`.
- The engine does **NOT** collapse them to one value — different partitions reach
  different engine-final Z1 (e.g. prob_31: 1245 → 1822/1736/1906; prob_9: 26 → 8).
  **So it is a per-partition attractor, not a global one.**
- BUT free-search's reactive tardiness-aware partition is **best or tied on 9/10**
  instances; the only master win was `interval_coloring` on prob_9 (8 vs 26, a
  small-Z1 regime). **None of the three area-surrogate masters reliably beats free.**
  ⇒ the assignment-basin lever is real but the area surrogates don't capture it;
  beating free needs a *true-tardiness* global assignment, not an area proxy.

**(b) Vary the construction ORDER with a relaxation-first rule.** `schedule_first`
relaxes geometry to a per-bay AREA cumulative resource, list-schedules each block
(EDD) into the earliest window that fits under capacity, and orders by that relaxed
entry time. Through the engine vs EDD/free-search:

| inst | free→eng | schedule_first→eng | Δ |
|---|---|---|---|
| prob_37 | 2723 | **2083** | **−23.5%** |
| prob_22 | 55 | **43** | **−21.8%** |
| prob_26 | 1861 | **1665** | −10.5% |
| prob_40 | 6663 | **6294** | −5.5% |
| prob_27 | 3531 | **3331** | −5.7% |
| prob_21 | 372 | **246** | −34% |
| prob_9 | 26 | **1** | −96% |
| prob_38 | 6909 | 6848 | −0.9% (wash) |
| prob_31 | 1245 | 1277 | +2.6% |
| prob_13 | 7 | 10 | +43% (loss) |

**keep-best multistart over {EDD, schedule_first, release} beat free on 5/8 in a
broader run, monotone (never regresses).** Wins persist at higher engine convergence
(MAX_OUTER 6). This is the corrected headline lever.

*Caveat:* engine-only local harness; the board may not echo sign-for-sign — but the
keep-best wrapper makes it monotone, so the downside is bounded at "no change."

## 8c. True-tardiness assignment — tested, CLOSES the assignment lever

Per the review's strongest suggestion: estimate `cost(block,bay)` not by an area
surrogate but by *actually solving a relaxation* — a 1-D area-cumulative schedule of
each candidate bay's blocks — then coordinate-descend the assignment to minimize total
estimated tardiness (`strategies.assign_true_tardiness`, `tt_bench.py`). Through the engine:

| inst | free | true_tardiness | sched_first + true_tard |
|---|---|---|---|
| prob_31 | **1245** | 1641 | 1714 |
| prob_38 | **6320** | 7482 | 6848 |
| prob_40 | **6947** | 7803 | 7790 |
| prob_27 | **3410** | 3841 | 3470 |
| prob_24 | **192** | 240 | 224 |
| prob_33 | 2784 | **2767** | 2795 |
| prob_9 | 26 | 7 | **1** (the win is schedule_first's order, not the assignment) |

**It loses to free-search on 6/7** (tie on prob_33). So even a *true-tardiness* objective
does not beat free-search — confirming the review's own hypothesis that the missing
ingredient is **crane interaction + exact downstream packing feasibility**, which *no*
analytical/relaxation assignment captures but free-search's reactive geometric placement
does. **The assignment lever is closed across four objectives.** The remaining frontier is
the geometry/placement model (§12 #2, the last unchanged assumption).

## 8d. Geometry axis: the joint peak-window re-pack probe  (added per review)

`peak_repack.py`. The single-block probe (0/198, §10) froze neighbors — precisely the
case where nesting cannot help. The joint probe re-packs the co-present set + the tardy
block TOGETHER (exact polygons, full integer grid, all orientations; crane ignored =
optimistic upper bound):

- **Construction incumbents: 49/50 peak windows admit a joint re-pack that fits the
  tardy block** (prob_38 10/10, prob_27 10/10, prob_31 10/10, prob_40 9/10, prob_21
  10/10). The spatial headroom is REAL and it is a **coordinated-move phenomenon** —
  reachable only when neighbors move together, invisible to any single-block
  neighborhood. This is why bbox-corner local search never finds it.
- **Engine-converged incumbents: STILL 49/50** (prob_38 10/10 with windows of 10–26
  co-present blocks; prob_27 10/10; prob_31 10/10; prob_40 9/10; prob_21 10/10;
  `solver_logs/peak_repack_converged.log`). **The engine converges WITHOUT harvesting
  the coordinated spatial headroom** — none of its moves (single-block reinsertion,
  swaps, make-room) can reposition a whole window at once. This does not contradict the
  cross-bay CP-SAT optimality proof: that proof was over the CP model's restricted
  position set, not the full integer grid.

**The conversion test closes the axis — with a mechanism.** `repack_convert.py` drops
each re-packed window into the real solution (tardy block rescheduled on-time, everyone
else untouched) and runs the full shapely `check_feasibility`:

- **Conversions: 0/50.** And the failure is univocal: **every failure is Stage 2 — crane
  ENTRY (20/20 in the stage diagnostic).** Not outside-window overlap, not ordering: the
  crane cannot LOWER blocks into the dense nested arrangements. Dense nesting requires
  placing blocks under/inside other blocks' vertical sweep paths (the j ≥ k rule), which
  the crane physically forbids.

**FINAL VERDICT ON GEOMETRY: the axis is CLOSED, and we now know WHY.** The binding
resource at congestion peaks is not 2-D area (49/50 headroom exists statically) but the
set of *crane-reachable* configurations — a strictly smaller feasible set. And the
crane-feasible subset is already jointly optimized: the cross-bay CP-SAT kill-gate
(which encoded exact pairwise crane constraints) proved converged solutions optimal over
24-block joint windows. The two experiments are complementary: static headroom exists
(this probe), but everything reachable by a crane is already harvested (kill-gate).
**Tardiness in this benchmark is crane-bound, with direct experimental proof.** The
methods-log intuition ("geometry/crane-bound, not area-bound") is now a demonstrated
mechanism. Remaining levers are schedule-side only (v27's order seeds ship-ready).

## 9. Decomposition  (Part 9)

The objective separates cleanly:
- **Z1 (tardiness) is per-bay-separable given the assignment.** A block's exit time
  depends only on the other blocks *in its bay*. So with assignment fixed, the problem
  is **M independent per-bay packing-over-time subproblems**.
- **Z3 (preference)** is fully separable per block (a function of its assigned bay).
- **Z2 (load balance)** is the only cross-bay coupling, and it is near-irrelevant (w2≈3–10).

⇒ **The natural decomposition is: (1) a global bay-ASSIGNMENT master problem,
(2) independent per-bay packing subproblems.** Evidence it is the right grain: the
cross-bay CP-SAT kill-gate proved the converged solution optimal over *joint* 24-block
cross-bay windows (relocated = 0), i.e. cross-bay coupling at the solution is already
exhausted — the residual leverage lives in the *assignment*, not in cross-bay repair.

Time-window decomposability differs by family: **Family A** congestion is localized to a
few short windows (`p2_temporal.py` `n_busy_windows` 0–5, `frac_busy` ≤0.4) → genuinely
decomposable in time; **Family B** is one pervasive window → not time-decomposable.

## 11. Submission history as controlled experiments  (Part 11)

Read of `dev/SUBMISSION_LOG.md` (25 versions). Board = 6 problems, **latest-only,
tier-only feedback** (~1 bit / 12 h).

- **Consistently improved Z1/tardiness:** throughput→depth (v20 compiled geometry +
  move-count slicing: P3 −27.6%, P4 −4.9%; v21 drop-confirm: P2 −12.8%, P5 −6.6%) and
  **order-quality** (v24 EDD reinsertion order in shake: P4 −2.4%, *all else byte-identical*
  — the only "clean monotone" win in weeks).
- **Helped only Z2/Z3 or were inert:** v14 balanced-assignment restart (board no-op),
  v9 Gurobi-on (P6/Z-ish lever).
- **Regressed / roulette:** v10 ALNS regret-2 (P3 +38%), v22 diverse shake (downgrade —
  "depth > breadth"), v25 due-spread assignment seed (P2 roulette), v23 rebuild-gate
  (server no-op — only changed short-budget behavior).
- **Marginal contribution pattern:** every gain came from *more/deeper descent* or
  *better order of the same moves*; every *trajectory-perturbing* heuristic was a coin
  flip because **the greedy descent is chaotic (basin swings 30–40% on tiny perturbations)**.
- **Dependency graph:** v8(floor) → {v20 geometry-speed, v21 drop-confirm} → v24
  (order-quality) is the productive spine. The assignment branch (v14, v25) and the
  shake-diversity branch (v22) are dead.
- **THE unchanged assumption across all 25 versions:** **bounding-box placement** (every
  version generates candidate positions only at placed blocks' bbox corners) and
  **forward EDD-greedy construction**. Both were never questioned. (§5/§8 examine them.)
- **Abandoned-too-early?** None obviously — the team was thorough. The closest is that
  *construction order* was only ever EDD; `release` order (§7) was never tried.

## 12. Missing method families  (Part 12)

Absent from the solver, ranked by fit to the evidence:
1. **Capacity-aware global assignment** (min peak *area* overflow over time, mandatory
   intervals). The shipped Gurobi assignment minimizes **pairwise crane-conflict count**
   with the earliest-presence window — it over-penalizes co-location in *large* bays and
   ignores actual area saturation. A capacity/knapsack-over-time objective is a different,
   more faithful Z1 surrogate. (Recommended, §8.)
2. **Irregular nesting / No-Fit-Polygon (NFP) placement.** Blocks are 0.59-fill concave
   polygons but are placed by bbox. NFP is an entire field absent here. *Tempered by the
   recoverability probe (§10): nesting headroom is not locally reachable; only worth it as
   a global re-pack, high effort / uncertain payoff.*
3. **Column generation / set-partitioning** over per-bay feasible schedules (columns =
   sequences of packings; master selects + prices congestion). The "correct" exact
   decomposition for §9, but heavy to build and the per-bay subproblem is itself the hard
   packing problem.
4. **Schedule-first / cumulative-relaxation decomposition** (fix on-time entry/exit via a
   1-D area-cumulative tardiness model, then geometry-pack). Risk: area-feasible ≠
   packing-feasible (probe shows 0.73 area is already contended).
5. **Learned dispatching policy** (ML-guided order/placement). Risky on a chaotic landscape.

## 13. Assumptions challenged  (Part 13)

| assumption | verdict |
|---|---|
| EDD ordering is best | **Refuted for construction:** `release` order is ~25% lower Z1 (§7). EDD is best for *reinsertion* (v24), not construction. |
| Earliest-slot (ASAP) placement | **Upheld:** ASAP dominates ALAP/leveling empirically (§7). |
| Preferences should be followed | **Refuted:** following them is catastrophic for Z1 (prob_31 94708 vs 3423); they are soft vs w1 and must be re-optimized. |
| Bounding-box placement is fine | **Open but probably tapped:** the one never-questioned assumption; concave fill 0.59 suggests headroom, but the probe shows it is not locally recoverable (§10). |
| Tardiness is area-bound (the old per-bay MIP read) | **Refined:** with the tight mandatory-presence LB only 2/40 are area-infeasible; the rest are packing/crane-bound. |
| Local repair can still help | **Refuted:** cross-bay CP-SAT proves local optimality; the probe shows 0/198 single-block recoveries. |

*"If forbidden from writing another local-search move":* attack the **global assignment**
(the one lever the engine cannot re-derive) and the **construction order** — the two global
decisions made before any local move.

---

## 2. Top 20 discoveries

1. **slack ≥ 0 for all 7,500 blocks** → Z1 is 100% congestion-induced (never intrinsic).
2. **~21% of blocks have slack = 0** (zero-flex backbone: enter@release, exit@due).
3. **Two families** (A: proc≈7 localized congestion; B: proc 11–22 pervasive = hard set).
4. **Tight mandatory-presence Z1 lower bound** (peak ≤6.18× bay cap under pref) — far
   tighter than the methods-log area LB; gives a real optimality gap.
5. **Only 2/40 instances are truly area-infeasible** (prob_27, prob_38).
6. **96% of the preference assignment's bay-overload is reassignment-recoverable.**
7. **Bay preferences are near-deterministic but soft vs w1** (tardiness:pref ≈ 89:1).
8. **0.3% of blocks prefer a bay they don't fit in** (forced off-preference).
9. **Blocks are 0.59-fill concave**; **98.7% have only 2 distinct bounding boxes**.
10. **The whole solver places by bounding box** (candidate positions at bbox corners) —
    the single assumption unchanged across all 25 versions.
11. **0/198 tardy blocks are repositionable on-time with others frozen** — tardiness is
    globally locked, not locally recoverable (matches the cross-bay CP-SAT optimality proof).
12. **`release` ordering beats EDD on 28/40 (median −21% construction Z1).**
13. **`release` is non-monotone** (big Family-A losses) → a multistart seed, not a replacement.
14. **The reinsertion engine equalizes construction quality** (35% gap → ~1% after engine).
15. **release-seed engine-final wins 3/6, big** (prob_21 −37%, prob_9 −96%) → keep-best +EV.
16. **EDD is best for reinsertion order (v24); release is best for construction order** —
    different phases want different orders.
17. **Preference-following assignment is catastrophic for Z1** (prob_31 94708 vs 3423).
18. **ASAP slot dominates ALAP/leveling** — temporal load-leveling is a dead end.
19. **The problem decomposes into global assignment + independent per-bay packing.**
20. **The shipped Gurobi assignment minimizes pairwise conflict COUNT, not area
    saturation** — a capacity-aware objective is the untested refinement.

## Strongest alternative construction heuristic

**`release`-ordered construction used as a keep-best multistart seed** (run the engine
from both EDD and `release` constructions; keep the better). Median construction Z1 −21%,
engine-final net-positive, monotone by keep-best, never tried (the restart pool varies
shakes/assignment, never the construction order). It is *not* a silver bullet — the engine
equalizer caps its EV — but it is the one demonstrably +EV, shippable construction-side move.

## Most promising decomposition

**Global capacity-aware bay-assignment (master) + independent per-bay packing (sub).**
The assignment is the lever the engine cannot re-derive (methods-log: 14–69%); the
capacity-aware min-peak-overflow objective (using the §4 mandatory cores) is a faithful
Z1 surrogate that the shipped pairwise-conflict-count MIP does not capture.

## New algorithm ideas, ranked by expected impact and P(beat current)

| # | idea | mechanism | P(beats current on ≥1 eval problem) | effort | status |
|---|---|---|---|---|---|
| 1 | **`schedule_first` (relaxation-first order) as a keep-best multistart seed** | capacity-aware order carries 5–24% engine-final Z1 through to convergence on 5/8 incl. dense; keep-best ⇒ monotone | **~60%** | low | **VALIDATED locally (§8b)** |
| 2 | **Diverse-ordering keep-best multistart** (EDD + schedule_first + release) | union of #1's wins; never regresses | ~55% | low | VALIDATED locally |
| 3 | ~~NFP / concavity-aware geometry~~ | unlock the 0.41 concave dead-space | **~3%** | high | **CLOSED with mechanism (§8d): static headroom exists (49/50) but is crane-unreachable (0/50 conversions, all Stage-2 crane entry); crane-feasible set already CP-SAT-proven optimal** |
| 4 | ~~Global assignment (any objective)~~ | re-balance partitions | **~8%** | medium | **CLOSED — tested 4 objectives (area-overflow, min-max, interval-coloring, true-tardiness-1D), ALL lose to free-search (§8b/§8c)** |
| 5 | Column generation over per-bay schedules | exact decomposition of §9 | ~10% | very high | not built |
| 6 | Intentionally-infeasible start + global feasibility descent | a non-local repair architecture | ~12% | high | untested |

The discovery vs the first draft: **construction is NOT exhausted.** It washes out only for
similar greedy orders on the same partition. A *capacity-aware relaxation-first order*
(`schedule_first`) is a real, monotone, **full-40-validated** lever (#1: 26 wins/14 ties/0
regressions). The **assignment lever is now CLOSED**: four objectives (three area-surrogates +
a true-tardiness 1-D relaxation) were each benchmarked through the engine and **all lose to
free-search** — because every analytical surrogate omits the crane + exact-packing feasibility
that free-search's geometric placement already uses reactively. The last untouched
architectural axis is therefore the **geometry/placement model itself** (#3).

## 10 solver architectures NOT resembling greedy→reinsertion (with verdicts)

| # | architecture | verdict |
|---|---|---|
| 1 | **Relaxation-first: schedule (area-cumulative) → geometry-pack** | **TESTED, WINS** (§8b): `schedule_first` order −5..−24% engine-final on 5/8. Build it. |
| 2 | Assignment via min-max congestion (capacity flow) | tested — loses to free-search (§8b). |
| 3 | Assignment via area-overflow minimization | tested — loses to free-search. |
| 4 | Assignment via interval-graph coloring | tested — wins only prob_9 (small-Z1); loses elsewhere. |
| 5 | True-tardiness global assignment (exact over a compressed per-bay tardiness estimate) | NOT built; the open lever (§ idea #3) — partitions do diverge, free-search is myopic. |
| 6 | Backward / latest-fit scheduling from due dates | partially probed via ALAP slot (loses); a full backward *constructor* untested. Low prior. |
| 7 | Intentionally-infeasible start + global feasibility repair (penalty/relaxation descent) | untested; the engine's repair is local, so a global infeasible→feasible descent is genuinely different. Medium-interest. |
| 8 | Column generation / set-partition over per-bay packing-schedules | exact decomposition (§9); very high effort; per-bay sub is the hard packing. |
| 9 | NFP / irregular-nesting placement (global re-pack) | probe-discouraged (0/198 locally recoverable); only as global re-pack. |
| 10 | Learned dispatching policy (ML order/placement) | risky on a chaotic landscape; needs the multistart wrapper anyway. |

**Net:** of the genuinely-different architectures, **relaxation-first (#1) is the one that
empirically beats the current pipeline.** The assignment-master family (#2–4) was built and
loses to free-search; the true-tardiness assignment (#5) and infeasible-start repair (#7)
are the most promising *untested* directions.

## Experiments to implement immediately

1. **Add `schedule_first` (relaxation-first order) as a keep-best construction seed**
   (`strategies.order_schedule_first`). Locally validated: −5..−24% engine-final on 5/8
   incl. dense (prob_37/22/40/26/27). Keep-best ⇒ monotone. Full-40 `OGC_MAX_OUTER` sweep,
   then ship if non-regressing.
2. **Stack EDD + schedule_first + release as the multistart pool** (keep-best union).
3. **Do NOT pursue more assignment objectives** — area-overflow, min-max congestion,
   interval-coloring, AND true-tardiness-1D all lose to free-search (§8b/§8c). The lever is closed.
4. **Use the tight mandatory-presence LB as a live optimality gauge** — stop optimizing
   instances within ε of the LB; spend budget where the gap is large.
5. **(research) Geometry is the last untouched axis** — prototype an NFP/concavity-aware
   candidate generator on a congested window and re-probe recoverability at the *global* level.

## Experiments never to repeat

- Static/area-balanced/preference-following assignment rules (all lose to free search).
- ALAP / congestion-leveling slot timing (lose to ASAP).
- minslack / SPT / area-desc construction ordering (far worse than EDD).
- Single-block local repositioning or any local repair for Z1 (0/198 recoverable;
  cross-bay CP-SAT already proved local optimality).
- Shake diversification (v22) — depth > breadth, already lost on the board.
- Treating preferences as hard constraints.

## 14. Implementation roadmap (updated 2026-07-03: 1 & 2 DONE)

1. ✅ **DONE — v27**: `order_schedule_first` + `release` as keep-best Phase-4 seeds,
   tardiness-dominance + keep-best gated. Full-40: 26W/14T/0R, −11.2% aggregate Z1.
   `archive/artifacts/submission_v27.zip`. NOT sent.
2. ✅ **DONE — v28**: `_fastslot`, a C port of the engine's slot search (84% of engine
   time → C). 0 mismatches / 470k real calls; full-pipeline byte-identical at fixed
   workload; **3.3–4× wall speedup** ⇒ monotone deeper descent at any budget. Ships via the
   masked-blob mechanism with a pure-Python fallback (`OGC_FASTSLOT=0` reverts to v27).
   `archive/artifacts/submission_v28.zip`. NOT sent. **This is the highest-ceiling lever — throughput→depth
   moved the board 3× before (v16/v20/v21), and this is ~4×.**
3. **NEXT (server, unrestricted MIP)**: upgrade Phase 1.5 to a time-indexed true-tardiness
   assignment MIP (Gurobi→Xpress), deployed as *another keep-best seed*, never an override
   (the area/true-tardiness overrides all lost — §8b/§8c). Zero-downside as a seed.
4. **Grow the seed portfolio each cycle** — slot-semantics variants, placement-score
   scalings, relaxation granularities. Monotone free upside; compounds with #2's 4× (more
   seeds evaluated per run).
5. **(ongoing)** Mandatory-presence LB as the convergence/triage signal.
6. **Closed — do not revisit:** global bay-assignment as a Z1 override (4 objectives lose);
   NFP/geometry (crane-bound, proven §8d); local single-block repair (0/198 + CP-SAT proof);
   shake diversification; slot-timing rules.

**How rank-1 is reached (the honest synthesis):** not a missing algorithm — the algorithmic
axes are closed with mechanisms. The gap is **execution**: (a) engine throughput (v28's 4×,
and a fuller C port of `_try_place_block`/candidate-gen beyond the slot search), (b) a deep
keep-best seed portfolio (v27 + MIP seeds + more), (c) shipping cadence (every 12h slot
carrying a monotone change). Plus the field must cooperate — a 1-bit/12h blind channel caps
how fast anyone climbs.

