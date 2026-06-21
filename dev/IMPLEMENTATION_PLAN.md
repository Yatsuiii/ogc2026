# OGC2026 — Implementation Plan: incremental-checked reinsertion engine

**Audience:** an implementer (Sonnet) executing this with minimal extra context.
**Goal:** replace the old `baseline→multistart→LNS→polish` pipeline in
`submission/myalgorithm.py` with a capped-baseline + incremental-feasibility-gated
reinsertion engine that was validated to beat full-budget baseline by 54–88%
while staying feasible.

Read `memory/project_ogc2026_status.md`, `memory/project_ogc2026_architecture.md`,
and `memory/ogc2026_build_operations_ordering_bug.md` first.

---

## 0. The core idea (why this works)

These instances are crane-constrained, high-density temporal packing problems
where w1 (tardiness) dominates. Baseline EDD greedy is decent but is an *anytime*
algorithm that eats the whole time budget, and its placements leave many blocks
tardy that COULD enter earlier. The win: take baseline's feasible solution, then
repeatedly re-place the most-tardy blocks at earlier crane-feasible slots. The
only reason this wasn't possible before: validating each move with full
`check_feasibility` is ~150–300ms (too slow), and our move encoding had an
EXIT/ENTRY ordering bug. Both are now solved.

**Two enablers (already validated, see `dev/incr_validate.py` + `dev/proof_engine.py`):**
1. **Incremental feasibility checker** — validates a single-block insertion by
   calling utils' OWN `check_entry`/`check_exit`/`check_collisions` on only the
   temporally-overlapping blocks. Proven: 0 false-feasibles / 0 false-infeasibles
   vs full check across 880 moves, 39–68× faster.
2. **EXIT-before-ENTRY encoding fix** — already applied to
   `myalgorithm._build_operations`. Do NOT regress it.

---

## 1. Already done (verify present, do not redo)
- `submission/utils.py` and `submission/baseline_greedy.py` synced to v1.1.
- `myalgorithm._build_operations` emits EXIT-before-ENTRY, sorted by block_id.
- `myalgorithm._compute_objective_approx` uses `w2 * math.floor(z2)`.
- Baseline is called with (near-)full remaining budget in current code — this
  will be REPLACED by the budget policy below.

## 2. Files
- EDIT: `submission/myalgorithm.py` (only this file).
- DO NOT MODIFY: `submission/utils.py` (server overwrites it), `baseline_greedy.py`.
- Reference (throwaway, do not ship): `dev/incr_validate.py`, `dev/proof_engine.py`.

## 3. Components to PORT into myalgorithm.py (faithfully — they are validated)

### 3a. `_blk` helper + `_incr_feasible_insert` (the keystone)
Port verbatim from `dev/incr_validate.py` (functions `_blk` and
`incr_feasible_insert`), renaming `incr_feasible_insert` → `_incr_feasible_insert`.
It needs these imports at top of myalgorithm.py (add if missing):
`from utils import Bay, Block, check_entry, check_exit, check_collisions, check_feasibility`.

Signature: `_incr_feasible_insert(prob_info, bays, assignments, Xbid, Xa) -> bool`
- `assignments`: current state dict (bid→assignment) **WITHOUT** Xbid.
- `Xa`: candidate assignment dict for Xbid with keys
  `bay_id, x, y, orient_idx, entry, exit`.
- Returns True iff inserting Xbid keeps the FULL solution feasible.
- It is a conservative superset of Stage-5's checks → never false-feasible.
  Keep the conservative interval conditions exactly as written.

### 3b. The engine loop
Port the loop body from `dev/proof_engine.py::engine` into a new function
`_reinsertion_engine(prob_info, bays, blocks_data, bay_weights, w1,w2,w3,
assignments, bay_placed, bay_schedule, bay_loads, best_obj, deadline) ->
(best_sol_dict, best_obj)`.

Loop (proven form):
```
while time.time() < deadline:
    prio = blocks sorted by  -(w1*tardiness_i + w3*pref_penalty_i)   # worst first
    round_acc = 0
    for bid in prio:
        if time.time() > deadline: break
        old = _remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)
        new = _try_place_block(bid, prob_info, bays, bay_placed, bay_schedule, bay_loads, bay_weights, w1,w2,w3)
        if new is None:
            _insert_block(old, ...); continue
        if not _incr_feasible_insert(prob_info, bays, assignments, bid, new):   # assignments lacks bid here
            _insert_block(old, ...); continue
        _insert_block(new, ...)
        newobj = _compute_objective_approx(prob_info, assignments, bay_loads, bay_weights)
        if newobj < best_obj - 1e-6:
            best_obj = newobj; round_acc += 1
        else:
            _remove_block(bid, ...); _insert_block(old, ...)   # revert
    if round_acc == 0: break
return {"operations": _build_operations(assignments)}, best_obj
```
Notes:
- `_remove_block`/`_insert_block` already keep both `assignments` and the per-bay
  lists in sync (verify by reading them).
- After `_remove_block(bid)`, `assignments` has no bid, so the
  `_incr_feasible_insert(..., assignments, bid, new)` call sees the correct
  "state without X". This ordering is REQUIRED.

## 4. New `algorithm(prob_info, timelimit)` control flow

Replace the body after parsing weights/bays with:

```
t_start = time.time()
... parse w1,w2,w3, blocks_data, bays_data, bays, bay_weights ...

# ---- Phase 1: baseline to a FEASIBLE floor (feasibility is paramount) ----
base_budget = min(max(0.35 * timelimit, 15.0), 0.60 * timelimit)
sol = bg.greedyalgorithm(prob_info, base_budget)
r = check_feasibility(prob_info, sol)
if not r["feasible"]:
    # feasibility > optimization: give baseline much more time, then simple repair
    remain = timelimit - (time.time() - t_start)
    if remain > 5:
        sol = bg.greedyalgorithm(prob_info, max(remain - 3.0, 5.0))
        r = check_feasibility(prob_info, sol)
    if not r["feasible"]:
        sol2 = bg.greedyalgorithm(prob_info, max(timelimit - (time.time()-t_start) - 2.0, 3.0), repair_mode="simple")
        r2 = check_feasibility(prob_info, sol2)
        if r2["feasible"]:
            sol, r = sol2, r2
    if not r["feasible"]:
        return sol   # best effort; nothing else we can do

best_sol = sol
best_obj = r["objective"]

# ---- Phase 2: incremental-checked reinsertion engine on remaining time ----
engine_deadline = t_start + timelimit - 2.0     # 2s buffer for final check
if time.time() < engine_deadline:
    assignments, bay_placed, bay_schedule, bay_loads = _parse_solution(prob_info, best_sol)
    cand_sol, cand_obj = _reinsertion_engine(
        prob_info, bays, blocks_data, bay_weights, w1, w2, w3,
        assignments, bay_placed, bay_schedule, bay_loads, best_obj, engine_deadline)
    # ---- Phase 3: adopt only if FULL check confirms feasible AND better ----
    rc = check_feasibility(prob_info, cand_sol)
    if rc["feasible"] and rc["objective"] < best_obj - 1e-6:
        best_sol, best_obj = cand_sol, rc["objective"]

return best_sol
```

Rationale for budget: the engine improves faster per second than baseline
(prob_11: engine 27→6M in 40s vs baseline 27→13M in +60s), so cap baseline and
give the engine the majority of the budget. The re-run-on-infeasible branch is
cheap insurance against dense 300-block instances that need more baseline time.

## 5. Safety invariants (MUST hold — these protect against −1 leaderboard scores)
1. **Never return infeasible if a feasible one exists.** `best_sol` starts as the
   validated-feasible baseline; engine result is adopted ONLY after a full
   `check_feasibility` confirms feasible. (S5: belt-and-suspenders even though the
   incremental checker is proven.)
2. **Never return worse than baseline.** Adopt engine result only if
   `rc["objective"] < best_obj`.
3. **Never exceed timelimit.** All loops gate on `time.time()`; keep the 2s buffer.
   The final `check_feasibility` on 300 blocks is ~25ms, well within buffer.
4. **Keep the EXIT-before-ENTRY ordering** in `_build_operations`.
5. Seed RNG deterministically (`random.Random(42)`).

## 6. Stage A = ship the above (HIGH confidence; this is the validated engine)
After implementing, run acceptance tests (section 9). Expect large wins on
prob_4/5/8/11 etc. If green, this is submittable.

## 7. Stage B = make-room ruin-and-recreate (OPTIONAL, experimental — only after A is green)
The single-block engine can't move a tardy block X if X's desired early slot is
occupied by a block Y that itself has no slack. Make-room move:
- Pick a tardy block X. Identify blocks occupying X's bays during
  `[release_X, current_entry_X]` whose footprint AABB overlaps X's candidate bbox.
- Ruin = {X} ∪ {those blockers with slack}. Remove all, then re-insert all in EDD
  order via `_try_place_block` + `_incr_feasible_insert` gate.
- Accept only if `_compute_objective_approx` improves; else revert ALL.
Keep it behind the Phase-3 full-check adoption gate so it can never hurt. Validate
with the same harness pattern as `dev/proof_engine.py` before trusting. If it
doesn't beat Stage A in a bench, drop it.

## 8. Throughput optimization (OPTIONAL — only if benches show the engine is move-starved)
`_try_place_block` dominates runtime (~4–7 attempts/s), NOT the checker. To speed:
- Cache `bg._block_bbox(blk_data, oi)` per (bid, oi) in a dict.
- Lower `_MAX_CANDIDATES_PER_ORIENT` (e.g., 8) for n_blocks > 200.
- Optionally restrict reinsertion to the current bay + 1–2 most-preferred bays.
Do NOT change acceptance logic. Re-bench after each tweak.

## 9. Acceptance tests (run these; record before/after)
```
cd /home/Yatsuiii/ogc2026/dev
# Single-instance sanity (fast):
python3 bench.py --time 120 --instance prob_4.json
python3 bench.py --time 180 --instance prob_11.json
# Full suite at a realistic budget (long; background it):
python3 bench.py --time 300 --algos baseline ours
```
**Pass criteria:**
- EVERY instance: `ours` feasible == True (no None/infeasible, no crash, no timeout).
- `ours` objective ≤ `baseline` objective on every instance (ties OK on tiny ones).
- Strong wins (tens of %+) on the tardiness-heavy instances (prob_4, 5, 8, 11, …).
- No instance where `ours` > `baseline` (that would be a regression — investigate).
- Watch wall-clock: `ours` elapsed must stay under the `--time` budget (+~1s).

If any instance shows `ours` infeasible or worse than baseline → STOP, that breaks
a safety invariant. Most likely cause: a state-sync bug in remove/insert, or the
final adoption gate not applied. Re-check section 5.

## 10. Submission (only after section 9 is green; confirm with Raghav first)
- `myalgorithm.py` + `baseline_greedy.py` zipped at root (NOT in a subfolder),
  `utils.py` optional (server overwrites it), zip <15MB.
- Email the zip to submission@optichallenge.com FROM the registered address
  (raghavaryen@gmail.com). 12hr cooldown between accepted submissions.
- Sanity: unzip in a clean dir and run `algorithm(json.load(...), 60)` on one
  instance to confirm it imports and returns a feasible dict before sending.
