# Trusted OGC Base

Canonical base from now on:

- `archive/artifacts/submission_v81.zip` - server-best artifact supplied on 2026-07-13.
- `archive/submissions/submission_v81/` - clean extracted working tree from that zip.

Do not use older `archive/submissions/submission_v70*`, `v71`-`v77`, orphan `full40_*.json`, or
quarantined branches as bases. Local reproduction is not the authority here; the
server-scored v81 zip is.

Before creating a new submission zip from `archive/submissions/submission_v81/`, remove generated
cache folders such as `__pycache__` and `.ruff_cache`.

## 2026-07-13 experimental descendants

- `archive/artifacts/submission_v89_tuned_eject.zip`: reliable v81 binary stack plus a depth2/K12
  repeat-until-stalled ejection phase using only naturally leftover time. Direct dense
  incumbent probes are positive, but no integrated full-40 gate was run.
- `archive/artifacts/submission_v90_tuned_cscan.zip`: **UNTRUSTED**. Its C scan passed 24,600-call parity
  shadowing and was faster, but a focused pipeline process exited with signal 135.
- `archive/artifacts/submission_v91_best.zip`: current highest-upside experiment. It builds on v89, adds
  space-time blocker ranking only inside the final ejection phase, and passed compile/import
  checks. Direct probes improved prob26/prob27/prob38, but it has no integrated 300s or
  full-40 validation.
  - **Focused-integrated 300s validation (2026-07-16):** prob26 -6.25% and prob27 -4.67%
    vs v81, both feasible, final-eject fired. prob38 is **byte-identical to v81 (0 delta)**
    at this budget — Phase 7 (xbay relocate) consumes all leftover time so final-eject never
    runs. The direct-probe prob38 gain quoted above does not survive integration here.
    v91 is validated on 26/27 only; still no full-40 gate.
- **Component ALNS (`dev/alns_probe.py`), 2026-07-16:** keep-anchored beam destroy-and-repair
  is monotone-safe by construction and does find small gains (prob26 -0.92%, prob27 -0.56%,
  compounding a bit further when alternated with ejection), plus a validated but negligible
  "steal a vacated spot" mode (`ALNS_SPOTS=1`, +0.03% best case). All results are one to two
  orders of magnitude short of the 5% single-instance bar needed to matter for the 120M
  target. See `dev/METHODS_LOG.md` 2026-07-16 entries for the full readout and why exact
  discrete component CP-SAT was not built (already answered by the 2026-06-21 cross-bay
  kill-gate, which proved a 24-block window optimal on a converged incumbent). **Local
  evidence does not support reaching 120M via any local windowed repair mechanism.**
- `archive/submissions/submission_v93_fast_spacetime/`: v91 plus the optimized C scan. The earlier native
  failure has not reproduced across five isolated dense pipelines. It preserves prob26's
  v91 objective while finishing about 35s earlier and improves prob27 by 342,300.
- `archive/submissions/submission_v95_dense_split15/`: current strongest focused experiment. Dense instances
  split the final natural slack so Phase 7 stops 15s before the final deadline and
  space-time ejection can run; Phase 4 is not shortened further. Focused feasible wins on
  prob26/27/31/38/39 range from -0.39% to -6.25%. **No full-40 gate has been run.**
- **Macro destroy-and-reconstruct (`dev/macro_probe.py`), 2026-07-17, base v95:** 40-80
  block components (multi-seed, cross-bay), both keep-anchored and free modes, 60s direct
  probes on prob26/27/31/38/39. Anchored mode reproduces the incumbent exactly on 4/5
  instances (delta 0.00%) and finds one -0.05% accept on prob38; free mode never beats the
  incumbent and mostly times out without a complete reconstruction. **Scaling the destroy
  set 5-10x over the small-scale ALNS changed nothing — the local incumbent basin is closed
  for local destroy-and-reconstruct repair at both scales, both modes.** Consistent with
  the 2026-06-21 cross-bay CP-SAT proof (24-block window optimal by exact search). Also
  found and fixed a real false-negative bug in `_incr_feasible_insert` under out-of-order
  macro reinsertion (validated: forcing rejected keep placements through and checking the
  full state with the real Stage-5 checker showed they were genuinely feasible) — see
  `dev/METHODS_LOG.md` 2026-07-17 for the full trace and fix. Full readout, no full-40 run.
  **Next step per standing decision rule: a population of diverse full constructors that
  never visit this basin, not another neighborhood/beam/CP-SAT variant on it.**
- **`archive/submissions/submission_v96_population/`, 2026-07-17, forked from v95 (v95 untouched): CLOSED,
  all four constructors dead.** min_slack/regret/grasp were dead from the first
  shallow-settlement screen (+6.6% to +32.5% worse than v95 on every instance).
  congestion-pricing looked promising under a shallow settlement harness (-6.04% vs a
  weakly-settled v95 straw man on prob31), but that reference was wrong -- the real v95 300s
  integrated objective for prob31 is 10,753,255, not the harness's 12,590,833. A decisive
  budget-matched integrated test (only Phase 1 swapped, the rest of `algorithm()` untouched,
  single 300s run) gave congestion-integrated 12,089,868 -- **+12.4% WORSE than the true
  v95 reference.** Its shallow-settlement advantage was completely erased by v95's real
  Phase 2 engine + Phase 4 restarts. Closed per the standing decision rule (no repeat run,
  no p26/27/38 regression testing needed -- it never cleared the bar). prob39's earlier
  -3.21% reading was already flagged as non-reproducible noise; ignore it. Lesson: never
  judge a full constructor by a shallow local-polish settlement -- only a complete,
  budget-matched, single-run integrated pipeline is a valid comparison. See
  `dev/METHODS_LOG.md` 2026-07-17 for full detail.
- **`dev/temporal_master.py`, 2026-07-17: CLOSED.** Global geometry-free CP-SAT master (bay
  assignment + entry/exit timing + tardiness + workload/preference objective + coarse
  area-cumulative + crane-event non-overlap), realized via v95's own geometric kernel with
  the master's bay assignment as a hard pin. Audited against `full_cpsat.py`/`rich_cpsat.py`
  (geometry-included, anchored, not a duplicate) and prior closed assignment-only MIPs (no
  joint timing, not a duplicate) first -- proceeding was justified. On prob31 (true v95 300s
  reference 10,753,255): every one of 5 cut-and-realize rounds placed all 200 blocks
  individually but the full configuration was checker-infeasible at Stage 2 (crane
  obstruction) every time, with a different offending block set each round -- no
  convergence. The coarse area/timestamp relaxation is not a strong enough necessary
  condition for real 2D crane feasibility. Closed per the standing 5-round kill gate; the
  ">=10% beat v95" gate was never reached since no feasible realization was produced at all.
  See `dev/METHODS_LOG.md` 2026-07-17 for full detail.
- **`dev/grid1_ontime_oracle.py`, 2026-07-17: AXIS REOPENED. BOTH the first and second run
  are INVALID -- do not cite either 0/50 result, and do not claim spatial representation
  expansion is closed.** First run had three bugs (grid-bounds error dropping 50-65% of
  valid positions; search used the myalgorithm-patched strict-fastgeom slot function instead
  of authoritative Shapely; kept only the single locally-best candidate per domain). Second
  run fixed the grid bounds and the candidate fallback correctly (self-test 0/50 failures,
  confirmed), but its fix for the geometry-semantics bug was itself wrong: it switched to
  `S._py_find_earliest_slot` on the mistaken theory that a distinct function object meant
  unpatched behavior. It does not -- `S._py_find_earliest_slot.__globals__ IS
  baseline_greedy.__dict__`, the same shared namespace `myalgorithm` mutates (Python
  resolves globals by name at call time), and `myalgorithm` patches `check_entry`/
  `check_exit`/`check_collisions` inside that namespace too, not just the top-level slot
  function. The second run's 0/50 (self-test-clean) result still ran on strict-fastgeom
  semantics throughout. **Real fix:** load a genuinely independent copy of
  `baseline_greedy.py` via `importlib.util.spec_from_file_location` under a private module
  name never touched by the patch, use ITS `_find_earliest_slot`, and assert at import time
  that its `check_entry`/`check_exit`/`check_collisions` are exactly `utils`'s (script aborts
  otherwise). Confirmed genuinely different at runtime, not just assertion-satisfied: the
  same smoke target ran in 0.77s under the (still-patched) second run and **8.97s** under
  the fresh module -- matching the independently expected true-Shapely timing (~8.9s)
  almost exactly. Grid bounds, self-test, and candidate fallback are unchanged (already
  correct). **True-Shapely rerun COMPLETE, written to `dev/grid1_ontime_oracle_shapely.json`
  (the invalid `dev/grid1_ontime_oracle.json` from the second run is left in place,
  unmodified).** Timings scale consistently with examined-position count across all 50
  targets (prob26 2.4-14.5s; prob38 11.7-65.1s, heaviest target 32,056 positions examined) --
  authentic Shapely cost throughout, nothing suspiciously fast. Self-test: 0/50 failures.
  **Result: 50/50 targets, 29,705,924 total sampled weighted tardiness, ZERO recoveries in
  either domain** -- numerically identical to the invalid second run, now genuinely
  validated: true Shapely semantics do not change the outcome.
  **Verdict (narrow, as instructed): on these 50 worst-tardy targets, frozen-neighbor
  single-block spatial rescue FAILS under authoritative Shapely geometry.** This does NOT
  establish that all spatial or joint search is closed -- it is specific to these 50
  targets, the frozen-neighbor assumption (no joint multi-block reshuffle tested), and
  single-block relocation. The second run's broader "closes the entire coverage list" claim
  remains retracted. Consistent with (not proof beyond) the 2026-06-21 cross-bay CP-SAT
  proof and the 2026-07-17 temporal-master closure: these specific blocks' tardiness is
  congestion-bound under the frozen-neighbor condition. See `dev/METHODS_LOG.md` 2026-07-17
  for full detail.
- **`dev/single_blocker_rescue.py`, 2026-07-17: FIRST VERSION INVALID (four bugs), corrected
  and rerun -- stopped at kill gate, no win.** Tests whether displacing exactly ONE
  obstructing neighbor (not "everyone frozen") unlocks an on-time slot for a worst-tardy
  target, full-grid target placement + one jointly displaced blocker, both full-checked
  together. First version used `<=` instead of the checker's strict `<` on four of five
  timing gates, re-homed blockers only in the target's own bay, and kept only one
  representative target candidate per blocker. All fixed directly: gates now match
  `utils.py`'s Stage 2/3 conditions exactly (strict both sides), an obstruction-size
  histogram (0/1/2/3+) is recorded over every combination examined, blocker re-homing
  searches ALL fitting bays/orientations, and every unlocking candidate per blocker is tried
  until one succeeds. **Corrected rerun, single worst target per instance:** prob26 block 119
  (4,826 examined, histogram 0/0/10/4,816, 0 unique single blockers, 9.1s -- matches the
  reviewer's independent shadow check exactly); prob38 block 83 (22,100 examined, histogram
  0/0/0/22,100, 0 unique single blockers, 36.0s -- not independently checked before, now
  confirmed). Every candidate on-time position has 2 or (overwhelmingly) 3+ simultaneous
  obstructing neighbors, never exactly 1 -- nothing to attempt rehoming on either instance.
  Depth-1 axis stopped for both targets, not extended to top 10.
- **`dev/two_blocker_rescue_p26.py`, 2026-07-17: CLOSED, no improvement.** Direct finite
  probe against the actual 10 size-2 states from the depth-1 histogram (prob26 block 119,
  blockers 3 and 97, fixed on-time target placement bay0/orient2/entry17/exit36, 10
  grid-only x/y coordinates; prob38 has zero size-2 states). Both blocker insertion orders,
  all fitting bays/orientations for re-homing, every same-bay event time as a candidate
  entry (not just earliest), every fully feasible completion full-checked (not just the
  first). **Result: 460 checker-feasible complete configurations across 10 states x 2
  orders, ZERO improving.** Best complete objective found: 16,190,318, **+826,646 worse**
  than the 15,363,672 incumbent (Z1 +62, Z2/Z3 unchanged) -- both blockers land back near
  their own incumbent positions but at much later entries (97 at entry 70, 3 at entry 91),
  and that new displacement cost exceeds the target's recovered ~706,649 weighted
  tardiness. The ~4-5% p26 upside estimated going in was not realized. **Kill gate: no
  improvement across all ten states and both orders -> depth-2 line closed**, no escalation
  to depth 3, no beam/ALNS/integration, v95 untouched. Combined depth-1 + depth-2 verdict:
  for prob26 block 119, neither single- nor two-blocker (3, 97) displacement recovers the
  target at a net gain. Does not extend to other targets, blocker pairs, or depth-3 chains;
  does not claim broader closure. See `dev/METHODS_LOG.md` 2026-07-17 for full detail.
- **`dev/lazy_global_cpsat.py`, 2026-07-17: superseded mid-run, NO conclusion.** Global
  lazy-cut CP-SAT for whole-instance prob26 (sparse start, exact `cpsat_repair.py`-style
  pairwise gates added only for checker-found violations, rebuilt each round). Smoke test
  worked correctly (2 rounds, growing violation counts as expected from a cutting-plane
  loop). The full 900s run was killed by the OS (SIGKILL, memory pressure -- swap fully
  saturated) before any conclusive round, log lost to buffering. Superseded by a hard pivot
  to `dev/access_graph_beam.py` before a memory-safe rerun was attempted -- this is NOT a
  closed/failed axis, it is simply unfinished. If revisited: `python3 -u`, fewer CP-SAT
  search workers, more conservative candidate widening.
- **`dev/access_graph_beam.py` dynamic frontier, 2026-07-17: prob26 WINS (-5.05% vs v95),
  prob27 still short -- two-probe integration gate NOT CLEARED.** Genuinely from-empty
  constructive beam search (no incumbent/hint; v95 used only for geometry/slot-scan/state/
  final-checker). Replaced the fixed 3-block batches with a dynamic frontier (each state
  picks 2-3 of its next 8-10 most urgent remaining blocks, not a fixed pre-sorted batch;
  one forced-strict-EDD lineage is unconditionally kept in the beam). First version
  regressed badly (prob26 +3.8% worse than v95, prob27 +27% worse) -- root cause was NOT
  the frontier idea but a real performance bug: the expensive LOOKAHEAD=16 rollout ran on
  every single block instead of being batched, so construction blew its budget on the first
  half of the instance and emergency-degraded through the rest (confirmed directly via
  step-logged diagnostics: `beam=1` from step 72/150, remaining 79 blocks placed inside a
  0.7s window). Batching the prune cadence alone did not fix it (byte-identical result) --
  the real fix was reducing per-step branching (`AG_BEAM=6 AG_FRONTIER=8 AG_CHOOSE=2
  AG_PLACE_BRANCH=2 AG_LOOKAHEAD=6`), which let construction complete the full instance in
  ~41-48s with no collapse. **Final results:** prob26 14,588,676 (**-5.05% vs v95's
  15,363,672**, also beats the prior static-batch L16 arm by -3.9%); prob27 39,259,385 at
  this config (worse than v95 by ~16%), improving to 36,617,606 with more budget/branching
  (`AG_BEAM=8 AG_LOOKAHEAD=10`, still ~7-8% short of v95 but now beats the static-batch EDD-
  L16 arm by -3.2%, and budget remained unused -- 95.8s of 300s). **Gate status: only one of
  the required two heavy probes clears v95; `dev/access_graph_beam.py` stays isolated, no
  integration, no full-40, regardless of prob26's win.** Further prob27 budget/branching
  tuning is a live, favorable-trending option not yet pursued to a checkpoint. See
  `dev/METHODS_LOG.md` 2026-07-17 for full detail.

- **`archive/artifacts/submission_v99_race_portfolio.zip`, 2026-07-17: NEW LOCAL FULL-40 BEST.** Corrected
  v97 access-graph lineage plus hybrid189 core in a sequential keep-best portfolio, shipping
  the stable fastslot kernel. Full-40 at T=300/BATCH=8: **187,373,507, 40/40 feasible**, versus
  hybrid189 189,311,047 (**-1,937,540, -1.02%**), W/T/L 17/10/13. Preserves the target
  prob_26 access basin at **12,949,578** (-15.7%); prob_38 remains core-basin but regresses
  to 55,209,635 (+1.4%) because the access arm consumes time the core needs for its final
  convergence. Result: `dev/full40_v99_race_300.json`; report: `dev/v99/REPORT.md`; artifact
  sha256 `210db38015577528b80353ae084f65d4dd046b85cc5d11616118815a0ae21af6`.

- **`archive/artifacts/submission_v102_router.zip`, 2026-07-18: NEW LOCAL FULL-40 BEST.**
  Sequential extreme-core routing over v99: precompute/reuse the normal core baseline; skip access
  settlement only when `access_rung0 / core_baseline >= 0.90`. Full-40 T=300/BATCH=8:
  **187,178,918**, 40/40 feasible, versus v99 187,373,507 (**-194,589, -0.104%**), W/T/L
  7/27/6. It preserves prob26 at **12,949,578** and improves prob38 by 847,994 under contention.
  v100 native top-k and v101 process-parallel variants remain rejected due native signals 135/139.

Rejected 2026-07-18: `archive/workspaces/submission_v103_router_work` (access-first ordering + core-baseline-after
+ 0.75 skip ratio). Full-40 T=300/BATCH=8: 189,762,300, 40/40 feasible, vs v102's 187,178,918
(+2,583,382, +1.38% WORSE), W/T/L 1/31/8. The focused single-instance probe gate that motivated
it (isolated, no contention) was misleading — p27's apparent win (34,005,305 isolated) became a
loss under BATCH=8 contention (36,961,438). See `dev/METHODS_LOG.md` 2026-07-18 for the full
root-cause writeup. v102 remains canonical; do not repromote v103 without re-testing any future
variant under contended BATCH=8 conditions first.

Trust order:

1. `archive/artifacts/submission_v107_cheapgate.zip` - canonical base. Local full-40 185,698,210, 40/40
   feasible. Hidden server total 68,351,222: ties v102 on P1-P3, improves P4 by 87,406 and
   P5 by 1,024,480, but regresses P6 by 548,557; net -563,329 (-0.82%).
2. `archive/artifacts/submission_v102_router.zip` - previous local/server control, 187,178,918 locally and
   68,914,551 on the hidden server.
3. `archive/artifacts/submission_v99_race_portfolio.zip` - previous local base, 187,373,507.
4. `archive/artifacts/submission_v95_hybrid_stableblob.zip` - older local base, 189,311,047.
5. `archive/artifacts/submission_v97_access_graph_12m.zip` - hidden-P2/prob_26 specialist and access lineage.
6. `archive/artifacts/submission_v91_best.zip` - stable server control and stable-blob provenance.
7. `archive/artifacts/submission_v81.zip` - older server-proven canonical base.
8. `archive/artifacts/submission_v90_tuned_cscan.zip` - do not use until native stability is resolved.
