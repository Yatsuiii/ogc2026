# Submission v8-v95 audit

Date: 2026-07-17

## Scope and evidence rules

- Historical source is ZIP-first. A numbered ZIP is the submitted artifact when it exists;
  a directory is used only when no ZIP survives.
- `dev/SUBMISSION_LOG.md`, `dev/METHODS_LOG.md`, `dev/TRUSTED_RUNS.md`, and complete
  `full40*.json` files provide outcome evidence.
- Focused probes establish mechanism activity, not whole-solver superiority.
- Quarantined results are included only as negative or upper-bound evidence.
- Missing source is reported as missing. It is not reconstructed from memory.

Integrity findings:

- `archive/submissions/submission_v21/` was edited after `archive/artifacts/submission_v21.zip`; its SHA differs. The ZIP is the
  historical source.
- `archive/artifacts/submission_v44.zip` has `myalgorithm.py` under a subdirectory, so it was packaged incorrectly.
- `archive/submissions/submission_v48/` contains a nested copy of `archive/submissions/submission_v45/`; it is not a clean package.
- `archive/submissions/submission_v45`, v51, v52, v53, v54, and v55 have the same Python tree fingerprint. The
  v51-v53 names describe run-time ablations, not distinct stored algorithms.
- `archive/submissions/submission_v70/` is a mutable directory with no frozen ZIP. Several different v70 full-40
  files therefore cannot be assigned to one reproducible source snapshot.
- v71-v80 and v92 source trees are absent. Some v71-v77 result JSONs survive in quarantine.
- `archive/artifacts/submission_v81.zip` exactly matches `archive/submissions/submission_v81/`; `archive/artifacts/submission_v95_dense_split15.zip`
  exactly matches its directory.

## Quantitative summary

- Canonical v81 local full-40 at 300 seconds: **195,880,289**.
- Best complete historical run file: `full40_v70_fast_latest_gate300.json` at **193,576,892**,
  but its exact source snapshot was not frozen.
- Quarantined v73 run: **193,628,640**, but source is missing and the target mechanism failed.
- Per-instance oracle across every surviving complete full-40 file, including quarantined and
  noisy runs: **190,413,822**. An impossible perfect selector over all historical algorithms
  gains only **5,466,467 (2.79%)** over v81.
- The six largest v81 cells, prob38/27/39/26/33/31, contribute **77.26%** of the total.
- v81 objective decomposition: about **180,067,241** is current Z1 cost and **15,813,048** is
  Z2+Z3. Reaching 120M requires removing about **42% of all current weighted tardiness**.

Consequence: no classifier, per-instance gate, or keep-best selector over mechanisms already
run can approach 120M. A new capability must change the heavy-instance tardiness representation.

## Version-by-version audit

### v8-v20: core engine and first throughput transition

| Version | Material content | Evidence and disposition |
|---|---|---|
| v8 | Reinsertion engine, best-seen, entry cap, Gurobi assignment, plateau slicing, keep-best restarts | Server champion baseline; initially tier 3. |
| v9 | Gurobi default off | P6 regressed 8.6%; rejected. |
| v10 | ALNS/LNS/regret repair, optional SA | Board mixed and P3 much worse; family removed in v11. |
| v11 | CP-SAT tail plus optional ejection, resequence, preference relocation | Mixed board; preference relocation made no moves. |
| v12 | Tail-phase scheduling refactor | Intermediate plumbing; no independent winning row recorded. |
| v13 | Baseline cap and CP reserve carved from Phase 4 | P5 small win, P6 4.9% loss; reserve policy rejected. |
| v14 | Balanced assignment restart | Board no-op. |
| v15 | NumPy candidate-overlap ranking | Exact speed intermediate. |
| v16 | Bounding-rectangle memoization | Real throughput and P6 gain; strongest early speed signal. |
| v17 | Polygon identity memoization | Marginal versus v16; dropped. |
| v18 | Per-layer AABB prefilters | Exact but slower on real traffic; failed. |
| v19 | Pure-Python geometry and wall-clock slicing | Mixed board and timing cliff; superseded. |
| v20 | Compiled geometry and move-count slicing | Major board win, especially P3 and P4; foundational success. |

### v21-v39: trajectory control, C kernels, and cross-bay search

| Version | Material content | Evidence and disposition |
|---|---|---|
| v21 | Removed Shapely confirmation and optimized hot loops | Server P2/P5/P6 wins, P4 loss; proved throughput matters. |
| v22 | Randomized shake size and tardy share | Server downgrade; breadth-over-depth rejected. |
| v23 | Rebuild budget gate | Local short-budget win, server byte-identical no-op. |
| v24 | EDD reinsertion order inside shakes | Clean hidden P4 win with other cells tied; retained. |
| v25 | Due-spread assignment seed | P2 and P4 regressions; dominated by v24. |
| v26 | Z1=0 assignment MIP tiebreak and Xpress fallback | Local Z2/Z3 wins; later hidden P2 remained unchanged. |
| v27 | Schedule-first and release-order restart seeds | Strong construction probe, board attribution confounded by changed P3 instance; superseded. |
| v28 | Compiled fast slot search | Hidden P4/P5/P6 wins; retained. |
| v29 | CP retiming wiring, default off | Intermediate; later key bug showed it had never executed successfully. |
| v30 | Size-gated fastslot | Built for a false P3-cliff diagnosis; not promoted. |
| v31 | Cross-bay relocate with ejection | Hidden P4/P5 wins, P6 reserve-cost loss; mechanism retained. |
| v32 | Slot-wrapper marshalling reduction | Exact speed intermediate. |
| v33 | Existing ejection chain enabled by default | Kept in the later stack. |
| v34 | Compiled candidate generation and ranking | Exact, large kernel speedup; retained. |
| v35 | Virtual slot scan plus ejection/C stack | Hidden P3 and P5 wins, P4 trajectory loss. |
| v36 | C batch candidate scan | Full-40 10W/30T/0L, mean -4.92%; strongest clean speed rung. |
| v37 | Block-object memoization | 300-second full-40 small net win; retained in later stack. |
| v38 | CP-SAT reserve raised to 5% | Small 300-second local win; opportunity cost remained mixed. |
| v39 | C last-blocker cache, stacking v37/v38 | Strong local full-40 win; main pre-v43 base. |

### v40-v60: tail experiments, ablations, and MIP retiming

| Version | Material content | Evidence and disposition |
|---|---|---|
| v40 | Modern-base Z1=0 tiebreak | 300-second full-40 wash/slight loss; shelved. |
| v41 | Small-instance seeded stabilizer | Full-40 212.43M, worse than v39; rejected. |
| v42 | Online tied-operation-order recovery | Real local oracle wins, but hidden P3/P5 regressed; mixed and unsafe. |
| v43 | Order seeds, candidate polish, MIP retime integration, ABI rebuild | 210.90M; mixed versus v39. |
| v44 | MIP retime with 8% reserve | 209.63M, improvement but incorrectly packaged under a subdirectory. |
| v45 | Removed MIP reserve | 209.10M, better than v44; became the ablation base. |
| v46 | Instance-specific retime exclusions | 209.28M, worse than v45; overfit and reverted. |
| v47 | Narrower order/candidate-polish budgets | No independent trusted promotion result. |
| v48 | Subset-master MIP tail | No trusted win; source tree also contains nested v45 pollution. |
| v49 | Ejection depth5/K6 | Later controlled depth sweep showed shallow depth2 stronger. |
| v50 | XBay reserve increased to 15% | No trusted promotion result. |
| v51 | `no_order` ablation label | Stored tree is identical to v45; no new algorithm. |
| v52 | `no_polish` ablation label | Stored tree is identical to v45; behavior came from environment. |
| v53 | `no_mip` ablation label | Stored tree is identical to v45; behavior came from environment. |
| v54 | Repackage | Python tree identical to v45. |
| v55 | Repackage | Python tree identical to v45. |
| v56 | Instance-density detector | Helper-only intermediate; no trusted independent win. |
| v57 | Candidate polish disabled | Later local and hidden evidence did not support this attribution. |
| v58 | MIP retime disabled | Intermediate ablation. |
| v59 | Density-gated MIP retime with one-way latch bug | Sent behavior was order-dependent; not a sound base. |
| v60 | Candidate polish re-enabled with fewer trials | Intermediate, no frozen ZIP or trusted row. |

### v61-v70: exact tardy clearing and retiming repairs

| Version | Material content | Evidence and disposition |
|---|---|---|
| v61 | Fixed MIP gate leak plus Z1=0 tiebreak restart | Local -0.63%; hidden P2 later unchanged. |
| v62 | Whole-instance exact finite-candidate CP-SAT for n<=120 | Fired locally on prob1 with no gain; hidden P2 unchanged in v63 stack. |
| v63 | Deep make-room/bundle search | Hidden dense scores improved, P2 stayed 54,696. |
| v64 | Cross-bay CP-SAT phase | Experimental and removed in v65; no trusted win. |
| v65 | Restored polish and ungated retime defaults | Hidden P5 regressed 4.55%, P3 unchanged; rejected. |
| v66 | HiGHS fallback for tiebreak assignment | Server-dormant reliability change, not an objective lever. |
| v67 | Polish-only restoration with retime density gate kept | Local statistical tie; P5-safe fallback. |
| v68 | Exact low-Z1 tardy-clearing CP-SAT | Large real local gains, including prob14 -63.4%; major mechanism success. |
| v69 | Iterated tardy clearing and Z1 gate 24->100 | Hidden P3 -15.36%, P5 small win, P4 +4.27% loss; retained with caution. |
| v70 | Retiming key/soundness fixes, conservative non-strict C, P2-rich rescue, deadline tuning | Mutable, unfrozen branch. Full-40 files range 193.58M-203.99M; cannot identify one reproducible v70 artifact. |

### v71-v80: missing/quarantined branches

| Version | Surviving evidence | Disposition |
|---|---|---|
| v71 | No source; preference-eviction full-40 files around 199.3M-200.0M | Quarantined regression. |
| v72 | No source; preference-first and full-history runs at 195.69M/196.98M | Hidden P2 did not improve; server branch regressed. |
| v73 | No source; micro-CP result 193.63M | Mechanism failed target probes and was disabled; result quarantined. |
| v74 | No artifact or trustworthy on-disk result | Missing. |
| v75 | No artifact; session record says P2 constructor failed its probe gate | Missing/unverifiable. |
| v76 | No artifact or result | Missing. |
| v77 | No source; hybrid result 199.70M | Quarantined regression. |
| v78 | No artifact or result | Missing. |
| v79 | No artifact or result | Missing. |
| v80 | No artifact or result | Missing. |

### v81-v95: trusted reset and leftover-time ejection

| Version | Material content | Evidence and disposition |
|---|---|---|
| v81 | User-supplied server-best reset, removing failed P2-rich reserve | Canonical server-proven base; local 195.88M. |
| v82 | Corrected Gurobi preference sign | Local 195.33M, but prior equal-work tests showed assignment seeds settle worse; not promoted. |
| v83 | Re-run Phase 4 with leftover time | No trusted integrated win; same stored code as v85. |
| v84 | Engine-settle a feasible but initially worse Gurobi seed | Local 195.51M; did not beat the canonical branch decisively. |
| v85 | Same anytime-restart code as v83 | Duplicate experiment. |
| v86 | Z1=0 two/three-block bay cycles | Abandoned after weak probes; no trusted full-40. |
| v87 | Preference make-room with up to three evictees | Abandoned after weak probes; no trusted full-40. |
| v88 | One final depth7/K12 ejection sweep in natural leftover time | Direct feasible gains, but deep recursion was slow. |
| v89 | Repeated depth2/K12 final ejection | Better direct gains and speed than deeper variants. |
| v90 | Prepared-time C scan | 0/24,600 shadow mismatches; initial concurrent native crash, later isolated stability. |
| v91 | Space-time blocker ranking for final ejection | Integrated p26 -6.25%, p27 -4.67%, p38 tie because Phase 7 consumed the tail. |
| v92 | No submission artifact; dev-only component ALNS work | Keep-anchored ALNS produced only sub-1% gains. |
| v93 | v91 plus the later-validated v90 C blob | p26 same objective faster; p27 improved further. |
| v94 | Reserve 10 seconds of dense natural tail for final ejection | Focused p38 improvement. |
| v95 | Dense tail slice raised to 15 seconds | Focused feasible wins on p26/27/31/38/39; current designated best, no full-40. |

## Search-capability coverage

Already tested:

- construction orders: EDD, release, schedule-first, min-slack, regret, GRASP, congestion pricing;
- bay assignment: Gurobi/Xpress/HiGHS, balance, preference, due-spread, floor targets;
- local moves: reinsertion, swaps, cycles, make-room, deep-room, ejection, cross-bay relocation;
- local joint search: CP-SAT windows, rich candidates, ALNS from 8 to 80 blocks;
- retiming: MIP and corrected CP-SAT;
- whole-instance exact search: eager finite-candidate CP-SAT for n<=120;
- temporal-master decomposition: five geometry-realization rounds, all Stage-2 infeasible;
- speed: compiled geometry, slot search, candidate generation, batch scan, blocker caches, prepared-time scan.

## The untested representation gap

Every production version still generates only bottom-left bounding-box contact positions, then
caps them at 16 per orientation. Historical experiments established:

- `research/ontime_probe.py`: 0/198, but only current bay, entry at release, and grid step 2;
- R2.1: exhaustive timing adds nothing beyond event times, but only inside production positions;
- R2.3: deeper ranks/full sets inside the same bounding-box-contact representation are real but
  direct substitution worsens trajectories;
- rich CP-SAT grids use coarse block-dimension pitch, not grid step 1;
- ALNS spot seeding reuses positions already present in an incumbent.

The planned R2.4 complete oracle was never implemented. There is no all-bay, all-orientation,
grid-step-1 on-time result and no no-fit-polygon or directional crane-clearance candidate generator
in any v8-v95 source.

## Recommended next direction

Do not modify v95 first. Build the missing **complete frozen-neighbor on-time placement oracle**
against saved v95 incumbents:

1. Select the worst tardy blocks on prob26, prob27, prob31, prob38, and prob39.
2. Remove one target while freezing every other assignment.
3. Search every fitting bay and orientation.
4. Compare production contacts against exhaustive grid-step-1 positions.
5. Search every on-time event interval; verify a subset against every integer entry.
6. Full-check every claimed recovery with the authoritative checker.
7. Classify each recovery as timing-only, alternate-bay, grid-only, or combined.

Kill gate: if grid-only/combined candidates recover fewer than 2% of sampled weighted tardiness,
close spatial representation expansion. If they recover at least 5%, build one selective final
grid/NFP rescue phase and test it before changing construction or the main engine.

Secondary, lower-upside work: `scan_best_multi`/whole-`_try_place_block` C fusion from the old v46
roadmap was never built. It may buy several percent more search work, but historical oracle analysis
shows throughput alone cannot explain the 75.9M target gap.
