# OGC 2026 — Methods Log (every lever tried, with verdicts)

Consolidated record so the experimental history survives context compaction. Scoring is
RANK-based per problem (R − n_b, ties share max); the winnable ranks are the tardiness-bound
P3–P6; P1/P2 (Z2/Z3) are near-ties for all strong teams. v8 = our proven floor (was tier 3,
now **tier 5** as the field improved). Grading server has gurobipy/ortools/scipy/shapely/numpy.
Hard constraints: never auto-send; utils.py & baseline_greedy.py ship UNMODIFIED (we monkeypatch
from myalgorithm instead); 12h submission cooldown.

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

## MARGINAL / INERT
| method | verdict |
|---|---|
| CP-SAT window repair (v13, OGC_CPSAT, leftover-only now FRAC=0) | ~2% on P6 in isolation; true marginal on a converged base ~0.4%. Kept as leftover-only (can't regress). |
| Balanced bay-assignment keep-best restart (v14, OGC_ASSIGN_RESTART) | the probe says assignment is worth 14–69%, but the naive area×workload balance is mixed (3/5) and on the board (v14) found NOTHING extra server-side. Inert via keep-best. |

## CURRENT FRONTIER — engine throughput speedups (the only live forward lever)
Rationale: descent-limited + "cutting placement quality fails" (cap test) => keep cap-16 quality,
make each placement FASTER in code. Profiled the engine; targets are redundant geometry recompute.
All are **byte-identical per call** (memoize immutable geometry / vectorize an exact count).

| version | change | local evidence |
|---|---|---|
| **v15** (`submission/`) | numpy-vectorized candidate-overlap ranking (`_candidate_overlap_counts`) | byte-identical 1990/1990, 7.9× on that function (~15% of engine). |
| **v16** (`submission_v16/`) | + `bounding_rect` per-instance memoization (monkeypatch on Block) | clean-machine: −28% prob_38 / −29% prob_40 bare engine @70s; ZERO regressions on prob_1/3/5/13 (ties byte-identical); more deterministic. **v16 dominates v15.** |
| **v17** (`submission_v17/`) | + `_poly_from_verts` id-memoize (skip the LRU key rebuild) | ≈ v16 (−0.4% / tied at full budget; the −35% @70s was noise). **Marginal — recommend DROP, keep v16.** |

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
