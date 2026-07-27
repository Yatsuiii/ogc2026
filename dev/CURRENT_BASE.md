# Current OGC solver base

Updated: 2026-07-18

## Canonical base

- Artifact: `archive/artifacts/submission_v102_router.zip`
- Working tree: `archive/workspaces/submission_v102_router_work/` (immutable reference)
- Next experimental tree: fork v102 into a new versioned directory
- SHA256: `ca1fe266730206af6e0ccc5292ddba576cf39ca7836b448c27df6e503af641ab`
- Full-40 result: `dev/full40_v102_router_300.json`
- Objective: **187,178,918**, 40/40 feasible, T=300/BATCH=8
- Previous v99: 187,373,507; v102 improvement: **-194,589 (-0.104%)**

v102 is the only base for future solver changes. Never edit its directory or zip. Fork from the
zip into a new versioned working tree and compare against `dev/full40_v102_router_300.json`.

## Critical lineage

- Hidden-server P2 = 31,368 came from v97 access-graph, not bad server v95.
- v102 preserves that access basin locally: prob_26 = 12,949,578.
- v102 adds an extreme-core router over v99: it skips access settlement only when the measured
  rung0/core-baseline ratio is at least 0.90 and reuses the precomputed core baseline.
- Full-40 tradeoff versus v99: prob_38 -847,994, prob_31 -366,414, prob_32 -222,827;
  prob_27 +636,320, prob_33 +496,902, prob_28 +102,074.

## Promotion rule

Do not replace v102 as the canonical base unless a candidate is checker-feasible on all 40 and
beats 187,178,918 at the same 300-second full-40 protocol. Focus probes on preserving the
access wins while recovering the known core-budget losses before spending another full gate.
