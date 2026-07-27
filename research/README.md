# OGC 2026 — Research mission (2026-06-27)

Goal: discover a *fundamentally different* construction algorithm that lowers Z1
(tardiness), not tune the existing solver. **Read `reports/final_report.md` first.**

## Headline

Tardiness is 100% congestion-induced (slack ≥ 0 everywhere). After a good
assignment the problem is packing/crane-bound and tardiness is *globally locked*
(0/198 tardy blocks are locally repositionable on-time). The reinsertion engine
**equalizes construction quality**, so most construction levers wash out. The one
demonstrably +EV, monotone construction-side move found is **diverse-ordering
keep-best multistart** (EDD + `release` seeds); the biggest remaining structural
lever is **capacity-aware global bay-assignment**.

## Layout
- `ogc_lib.py` — loaders + per-block/instance feature extraction + the
  mandatory-presence / earliest-presence interval definitions.
- `pack.py` — controlled constructor (fixed order + assignment + slot-mode, reuses
  the shipped compiled geometry, empty-bay-window repair → always feasible).
- `strategies.py` — 8 ordering rules + 4 assignment rules (Parts 7/8).
- `engine_ab.py` — **decisive test**: construction → engine-final Z1 (deterministic).
- `ontime_probe.py` — recoverable-tardiness probe (0/198 result).
- `prototype_algorithms/release_multistart.py` — the #1 recommended prototype.
- `p1_dataset.py p2_temporal.py p2b_capacity.py p4_geometry.py p5_graph.py
  p6_predict.py p7_grid.py p_plots.py` — Parts 1–7 analyses.
- `statistics/ network_analysis/ feature_importance/ experiments/ solver_logs/
  graphs/ heatmaps/` — CSV + figure outputs.

## Key reproducible numbers
- `experiments/construction_grid.csv` — ordering×assignment Z1 (release: 28/40 wins).
- `statistics/capacity_test.csv` — only prob_27/38 area-infeasible; 96% reassign-recoverable.
- `solver_logs/engine_ab_results.csv` — engine equalizes construction.
- `feature_importance/tardiness_importance.csv` — proc/degree/core predict is_tardy (AUC .895).
