# OGC 2026 -- Roadmap v38..v47 (handoff document, written 2026-07-05)

Self-contained plan for the next 10 versions. Written so Raghav (or any assistant:
GPT/Antigravity/Cursor) can execute without prior conversation context. Read together
with `dev/SUBMISSION_LOG.md` (full board history + every experiment verdict).

---

## 0. CURRENT STATE (as of 07-05 ~06:00 UTC)

**Tip:** `archive/submissions/submission_v36/` (zip built + verified). Ships at the 06:38 UTC window.
Pipeline = baseline greedy (C-accelerated Phase 1) -> Gurobi Phase 1.5 (server-only)
-> reinsertion engine (Phase 2/3) -> Phase-4 restarts (legacy/conservative/assignment
rebuilds + shakes, keep-best) -> Phase 5 CP-SAT window repair (natural tail only)
-> Phase 7 cross-bay relocate (OGC_XBAY, 0.10 reserve from Phase-4 tail, full-check gated).
Three masked C blobs: `_fastgeom_blob` (polygon overlap), `_fastslot_blob`
(find_slot / find_slot_at / scan_best), `_fastcand_blob` (gen_ranked).
EJECT (ejection chains) ON since v33.

**v37** (= v36 + `_blk` memo in the incremental checker): byte-identical decisions.
Failed the 180s gate (+0.34%) but **WON the 300s re-gate: 6W/31T/3L, mean -0.365%**
(prob_12 flipped from +16.8% loss to -6.3% win -- the 180s verdict was budget
artifact). **Zip BUILT + verified; SHIPS the window after v36.** Doctrine addition:
close calls (<1% mean) are DECIDED at 300s, the server budget; 180s is the fast
screen only.

**Best known board cells (the endgame bank -- finals likely score a TEAM-CHOSEN
submission, per organizer Chair 07-04: "each team should choose the best one of theirs"):**

| cell | best value | version | note |
|---|---|---|---|
| P1 | 11280 | everyone | frozen across 16 submissions; may be at floor |
| P2 | 54696 | v21/v23/v24/v28/v31/v35 | binary cell: 54696 or 62696 |
| P3 | **335556** | **v35** | first code to break the 385235 attractor (-12.9%) |
| P4 | 8525794 all-time (v20) / 8721013 recent (v31) | | v35 rolled back to 8974164 |
| P5 | **22343786** | **v35** | all-time best by a wide margin |
| P6 | 49156582 | v28 | v31/v35 sit ~50.2-50.6M |

**Local full-40 lineage (wall-shaped 180s):** v31 -> v35: 29W/8T/3L mean -8.76%.
v35 -> v36: 10W/30T/0L mean -4.92%. Sole remaining loss vs v31 on the 40: prob_23 (+1.95%).

---

## 1. IRON RULES (do not violate)

1. **Submission mechanics:** zip of .py files only (count unconstrained), no raw .so
   (mask via `dev/mask_fastcand.py` pattern: XOR key `ogc2026-shipyard-xormask-v2` +
   base64 into a `K=`/`B=` blob .py). `baseline_greedy.py` md5 `793b4380...`,
   `utils.py` md5 `d38be094...` -- MUST ship byte-identical (monkeypatch from
   myalgorithm only). Raghav emails the zip from redlotusthepotus@gmail.com to
   submission@optichallenge.com. 12h cooldown between accepted sends; queue ~9-12h;
   the cooldown may INCREASE (organizer warning 07-04).
2. **Python 3.14 active locally**. The previous cp312 blobs caused raw 3.14 runs to
   segfault; v43 now rebuilds and masks blobs against the active Python ABI.
   Build .so: `gcc -O3 -fPIC -shared dev/<name>.c -o dev/_<name>$(python -c "import sysconfig; print(sysconfig.get_config_var('EXT_SUFFIX'))") -I$(python -c "import sysconfig; print(sysconfig.get_paths()['include'])")`
3. **The FULL-40 is the yardstick** (Raghav's directive; organizer-endorsed). Every
   version's SHIP GATE = full-40 wall-shaped run. Never sum raw objectives across
   instances; report W/T/L + mean %delta. 40/40 feasible REQUIRED. Net win required;
   zero-loss preferred. Close calls (<1% mean): re-gate at 300s (server budget).
   `PYTHONHASHSEED=0 python3 dev/full40.py submission_vXX out.json 180 8`
4. **Exactness ladder for any speed/port change** (all steps required before the gate):
   a) unit fuzz vs the Python composition (1000s of random cases, exact == on results);
   b) shadow run: both paths computed at EVERY real call across full pipeline runs on
      prob_2 + prob_26 + prob_38, classic result drives the run, 0 mismatches required
      (pattern: `dev/shadow_vcand.py`, `dev/shadow_cscan.py`);
   c) full-pipeline byte-identity at fixed iterations:
      `PYTHONHASHSEED=0 OGC_MAX_OUTER=2 OGC_MAX_RESTARTS=2 OGC_CPSAT=0 OGC_GUROBI=0
       python3 dev/run_one.py submission_vXX dev/instances2/prob_38.json out.json 1800`
      then `cmp` the solution JSONs vs the parent version (prob_2/26/38).
5. **Known traps:**
   - Wall time of ITERATION-CAPPED runs is NOT a speed metric: in-loop passes are
     wall-clock-sliced and re-absorb savings into rejected attempts. Judge speed by
     profile per-call numbers + fixed-WALL objective runs.
   - Fixed-iteration A/Bs UNDER-RATE stacked levers (EJECT's prob_31 "regression"
     flipped to a win at wall budget). The wall-shaped full-40 decides.
   - Any scan/checker bypass MUST gate on
     `bg._find_earliest_slot is _c_find_earliest_slot` -- Phase-4's conservative and
     legacy iterations install DIFFERENT slot semantics for their whole duration;
     bypassing them corrupts those restart candidates silently (found via shadow, 07-04).
   - Pure-speed changes are trajectory RE-ROLLS on the volatile small instances
     (prob_2/12/24/29 swing +-17..31% between any two versions). This is why v37 failed.
   - Assignment dicts / Block objects are never mutated in place (codebase invariant);
     memos keyed on their identity/fields are exact. Keep it that way.
6. **Records:** every send + row + verdict goes into `dev/SUBMISSION_LOG.md`. Keep every
   zip. The endgame designation needs the full per-cell history.

## 2. DEAD AXES -- do not re-attempt (all verdicts in SUBMISSION_LOG.md)

Assignment optimization (5 objective variants, incl. temporal-congestion MIP) --
free-search wins. Geometry re-packing -- crane-bound, CP-SAT-proven optimal locally.
Restart-config tuning (REBUILD_MIN etc.). Diversity/portfolio (seeds x depth x
constructors x truncation: 4 kill-gates, all lose to the default trajectory).
Rolling-horizon CP-SAT construction (loses 3x to baseline+engine). Per-bay scheduling
MIP. cp_retime (measurement artifact; default off). XBAY_FRAC=0.05 (1W/36T/3L, worse).
Order-seed restarts on the board. WSPT ordering. Always-on candidate position caps.

---

## 3. THE TEN VERSIONS

Ordered by (evidence x cheapness). Each: WHY -> WHAT -> HOW -> GATE -> EFFORT/RISK.
Rungs are independent unless noted; if one fails its gate, shelve and continue.

### v38 -- CP-SAT window repair gets a real budget (CPSAT_FRAC sweep)
- WHY: Phase 5 (`cpsat_repair.py`, exact CP-SAT re-optimization of contended windows)
  is proven (won P5 on the v13 board) but currently `OGC_CPSAT_FRAC=0.0` -- it only
  runs if Phase 4 leaves natural tail, which the modern fast engine never does. The
  reserve-from-Phase-4-tail mechanism already exists and is board-tested (that same
  v13; the v11 failure was reserving from the ENGINE -- don't do that).
- WHAT: default `OGC_CPSAT_FRAC` 0.0 -> 0.05 (and try 0.10). One-line default change.
- HOW: edit the default in myalgorithm; nothing else.
- GATE: full-40 at 180s AND 300s vs v36 (CP-SAT needs wall time; 180s may under-rate it).
  Watch the dense cells (prob_26/31/38/39/40) -- that's where tardy windows live.
- EFFORT: hours. RISK: low (full-check gated adoption; worst case the reserve is wasted
  -- which the gate will show as small dense losses -> revert).

### v39 -- last-blocker cache inside slot_search (C)
- WHY: `scan_best` = 51% of engine time; its inner loops OR over placed blocks per
  candidate entry. "Blocked" is commutative, so probe order is free: candidates
  overwhelmingly fail on the SAME blocker (the big block occupying the window).
  Trying the last blocker first short-circuits most scans.
- WHAT: in `dev/fastslot.c` `slot_search`, keep `static Py_ssize_t last_blk = -1`;
  at each stage try it first (if index valid & stage-condition holds), then loop the
  rest skipping it. Reset nothing -- staleness only costs one wasted probe.
- HOW: ~20 lines C. Rebuild, re-mask into the new version dir
  (`python dev/mask_fastslot-style script` -- copy mask_fastcand.py, adjust names).
- GATE: results must be BYTE-IDENTICAL (order changes speed, never the boolean) ->
  fuzz + byte-identity mandatory; then full-40. Remember v37's lesson: pure speed can
  net-negative on the volatile smalls -- if mean is positive but smalls flip, consider
  bundling with v42.
- EFFORT: ~1 day. RISK: low correctness, medium gate risk (re-roll).

### v40 -- C port of the incremental checker (_incr_feasible_insert)
- WHY: ~13s/60s of engine profile (v36) incl. 2.1M Block constructions; the checker
  runs on EVERY accepted-move candidate in shakes/eject/make-room/xbay. The v37 memo
  only shaved the Block churn; a full port removes the Python loop + check_entry/
  check_exit/check_collisions dispatch too.
- WHAT: `fastslot.c` (or new fastcheck.c) function
  `incr_feasible(packs, scheds, newpack_at_xy, entry, exit, ...)` implementing the
  EXACT logic of `_incr_feasible_insert` (myalgorithm ~line 1167): stage-1 local
  checks stay in Python; the geometry stages port. CAREFUL: it uses utils'
  `check_entry/check_exit(fast=True)` semantics -- read those in utils.py and mirror
  exactly (they differ from the slot-search sweeps in boundary rules; the packed-blob
  sweep code in fastslot.c is the same geometry family, reuse poly_overlap etc.).
- HOW: port + fuzz vs Python checker on random states + shadow on full runs (compare
  boolean per call -- the checker is called ~22k times/60s, cheap to shadow).
- GATE: byte-identity + full-40 at both budgets.
- EFFORT: 2-3 days (the exactness work dominates). RISK: medium -- boundary-rule
  mismatches are the classic failure; the shadow catches them.

### v41 -- prob_23: the last holdout (diagnose, then a keep-best lever)
- WHY: prob_23 is the ONLY training instance where the old board code (v31) still
  beats the tip (+1.95%). v37's trajectory improved it 5.5% -- the better basin is
  reachable. One cell may be hiding a mechanism that generalizes.
- WHAT: diagnosis first: run v31 and v36 on prob_23 at 60/180/300s with phase logging
  (the pipeline prints phase progress; capture stdout). Find WHERE v31's run gets its
  edge (baseline? engine? a specific Phase-4 variant? xbay?). Then build the smallest
  keep-best-gated lever that captures it -- e.g. if it's a Phase-4 rebuild variant
  timing, add that variant explicitly; if it's xbay reserve harm, per-instance-size
  gate the reserve.
- GATE: full-40 (the fix must not cost other cells).
- EFFORT: 1-2 days. RISK: low (diagnosis is free; lever is keep-best gated).

### v42 -- small-instance stabilizer (kill the +-17..31% rolls)
- WHY: prob_2/12/24/29 (and P2-class board cells) swing wildly between ANY two
  versions -- pure trajectory dice. Every future speed rung will keep failing gates
  on this noise (v37 did). On SMALL instances a complete pipeline run costs seconds,
  so brute-force diversity is affordable there (the portfolio kill-gates were on
  DENSE 250-block instances -- different regime, do not over-generalize them).
- WHAT: for instances with n_blocks <= ~120 (tune), after the normal pipeline
  converges, run K in-process restarts of baseline+engine with K fixed perturbation
  variants (e.g. the existing conservative/legacy starts + 3-5 seeded shake-restarts
  from the BASELINE state, each engine-converged), keep-best over the union via the
  full checker. Budget-boxed to the remaining wall.
- HOW: a Phase-8 in `_tail_phases` gated on n_blocks and remaining time; reuse
  `_restart_candidate` machinery.
- GATE: full-40 -- expect wins/ties concentrated on the small cells; MUST be 0-loss
  on dense (it must no-op there by the size gate).
- EFFORT: 1-2 days. RISK: low (keep-best). This one also RE-ENABLES shelved speed
  rungs (v37, v39...) by absorbing their re-roll noise -- re-gate them after v42.

### v43 -- candidate-generation cache (gen_ranked epoch memo)
- WHY: `gen_ranked` = 8.2s/60s (v36 profile), recomputed per (bay, orient) per
  placement attempt while the bay's placed set is unchanged between mutations.
- WHAT: epoch counter per bay: `_insert_block`/`_remove_block` bump `bay_epoch[j]`.
  Cache key (j, epoch, bb) -> candidates list. Blocks sharing dimensions hit often.
- HOW: pure Python dict + two increments; ~30 lines. The ONLY correctness risk is a
  mutation path that bypasses _insert/_remove_block -- grep `bay_placed[j].append`
  and `.pop`/`.remove` first; the baseline (Phase 1) has its OWN structures (cache
  must be engine-only: gate on the same `bg._find_earliest_slot is
  _c_find_earliest_slot` check).
- GATE: byte-identity (cache exactness) + full-40.
- EFFORT: ~1 day. RISK: medium (hidden mutation paths); the byte-identity test
  catches any miss.

### v44 -- EJECT depth/breadth sweep (cheap knob on a proven lever)
- WHY: EJECT (depth 3, K 4) predates the 5x throughput gains; deeper chains are now
  affordable. The pass is accept-or-revert -- deeper can only find more.
- WHAT: sweep OGC_EJECT_DEPTH in {3,4,5} x OGC_EJECT_K in {4,6} via env on the tip
  (no code change), full-40 each (6 runs, ~1.5h at 180s). Ship the best combo as a
  default change IF it net-wins; also re-check at 300s.
- EFFORT: hours (mostly compute). RISK: low.

### v45 -- P1/Z1=0 tiebreak phase (port v26's _phase_tiebreak onto the tip)
- WHY: P1 frozen at 11280 across all submissions; v35's local Z1=0 gains (prob_1
  -96%) did NOT move it -> the eval instance is tight, but the one UNTRIED weapon is
  the exact MIP tiebreak: v26 built `_phase_tiebreak` (Gurobi/Xpress Z2/Z3 target MIP
  + target-guided MOVE+SWAP, monotone no-op-or-win by construction; local prob_2
  -32.7% at the time). It reached the board only inside v27 (confounded by order
  seeds); never cleanly tested on a modern base. Server has gurobipy AND xpress.
- WHAT: port `_phase_tiebreak` + its helpers from `archive/submissions/submission_v26/myalgorithm.py`
  into the tip as a final phase (runs only when Z1==0, so P2-P6 cells byte-safe).
- GATE: full-40 (expect movement ONLY on Z1=0-reachable instances; must be 0-loss
  elsewhere). Board-wise it's a free roll on P1.
- EFFORT: ~1 day (port + validate). RISK: low (monotone gate), payoff uncertain.

### v46 -- scan_best batching across orientations (one C call per bay)
- WHY: after v39/v40, remaining per-placement Python is the (bay, orient) loop:
  bb/gen_ranked/scan_best per orientation (~2-6 per block). Fusing "evaluate ALL
  orientations of a block in one bay" into C removes another layer of round trips
  and lets C share the parsed bay across orientations.
- WHAT: `scan_best_multi(packs, scheds, [(base_pack_oi, bb_oi, cands_oi)...], ...)`
  -> best across orientations. Python precomputes per-oi candidates (or move
  gen_ranked in too -- stretch goal: whole `_try_place_block` inner body in C).
- GATE: full exactness ladder + full-40.
- EFFORT: 2-3 days. RISK: medium. Only worth it if v39/v40 gates showed speed still
  converts -- check the profile first (`SUB=submission_vXX INST=38 T=60 python3
  dev/profile_engine.py`).

### v47 -- consolidation + endgame designation
- WHY: by here the ladder has ~4-6 shipped rungs and several shelved ones. The last
  version is not a new lever: re-gate ALL shelved rungs (v37 memo, any failed speed
  rung) on top of the final tip WITH v42's stabilizer absorbing roll noise; ship the
  best full-40 performer as the final submission.
- WHAT: (a) recombination full-40 tournament of tip +- each shelved rung;
  (b) freeze the winner, send it, confirm the row;
  (c) ENDGAME: from `dev/SUBMISSION_LOG.md`, identify the per-cell best rows and the
  single best submission overall; when the organizers open the "choose your best"
  designation, designate accordingly (watch #announce on the OGC26 Discord for the
  mechanism). Keep every zip until the competition closes.

---

## 4. WEEKLY RHYTHM (cadence template)

Each ~24h cycle: (1) read the latest result email, log the row in SUBMISSION_LOG.md;
(2) send the current tip at the cooldown boundary; (3) while the queue runs, build the
next rung; (4) gate it (exactness ladder -> full-40); (5) zip + verify (lint
`ruff check --select F,C901`, md5s, isolated-extract smoke: unzip to a temp dir,
import myalgorithm, run prob_2 at T=60, expect feasible + blobs loaded).
One decision-relevant change per version. Never send an ungated zip.

## 5. TOOLING MAP

- `dev/run_one.py <sub_dir> <instance> <out.json> <T>` -- deterministic single run.
- `dev/full40.py <sub_dir> <out.json> [T=180] [batch=8]` -- the ship gate.
- `dev/profile_engine.py` (env: SUB, INST, T) -- engine cProfile.
- `dev/shadow_vcand.py`, `dev/shadow_cscan.py` -- shadow-test patterns to copy.
- `dev/fastslot.c`, `dev/fastcand.c`, `dev/fastgeom.c` -- C sources; build line in
  rule 2; mask scripts `dev/mask_fastcand.py` (copy-adjust for other blobs).
- Reference full-40 JSONs: rebuild anytime with full40.py (deterministic).
- Instances: prob_1-20 `dev/instances/`, prob_21-40 `dev/instances2/`.
- Board history + every experiment verdict: `dev/SUBMISSION_LOG.md` (READ IT FIRST).

## UPDATE 07-05: Xpress loads locally (MIP levers are locally validatable)
`pip install xpress` -> Xpress 47.01 (FICO Community license, ~500 var/row cap).
So the local interpreter now has BOTH active-ABI blobs AND a solver. This removes the "MIP is
server-only, unvalidatable" handicap that shelved v14. Community cap covers ~100-block instances
(prob_1/2/8-class, incl. the P1 analog); bigger Z1=0 instances hit the cap -> MIP returns None ->
phase no-ops (graceful, never crashes). Gurobi still not local; the tiebreak MIP tries Gurobi
first then Xpress, so local runs use Xpress, server uses whichever.

## v40 REVISED (profile-driven): the roadmap's v40 (incr-checker C port) is now a BAD trade.
v39 engine profile (prob_38): 71% is already in the two C kernels (scan_best 50%, gen_ranked 21%);
_incr_feasible_insert dropped to ~1.2s tottime (v37's _blk memo gutted its Block churn). Porting it
= ~7% ceiling at high correctness risk. Throughput is near its floor. So v40 = the QUALITY lever
instead: Z1=0 tiebreak (roadmap v45), ported from v26, now locally testable via Xpress. 18/40
training instances are Z1=0. Local: prob_2 5480->3690 (-32.7%, matches v26); prob_38 (Z1>0) no-op.
Monotone (keep-best, self-gates on Z1>0). OPEN: does it beat v39's Phase-4 on Z1=0 at 300s, or does
the 20s reserve hurt? -> full-40 @300 gate decides.
