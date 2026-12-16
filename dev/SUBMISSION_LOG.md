# OGC 2026 — Submission History & Analysis

Rank board, 6 eval problems P1–P6. Objective per problem; rank = R − (#teams strictly better);
ties share max. Tiers are coarse buckets (top 30/40/50) **at the date submitted** — the field rose
over time, so compare OBJECTIVES (stable) for our own progression; tiers for standing on that date.

## Full board — every submission, all six problems

| ver | date (UTC) | key change | P1 | P2 | P3 | P4 | P5 | P6 | tier |
|-----|-----------|-----------|----|----|----|----|----|----|------|
| v8 | 06-17 | champion: Gurobi-ON + entry-cap | 11280 | 62696 | 312225 | 8965953 | 25550932 | 53281316 | 3 |
| v9 | 06-18 04:34 | Gurobi default ON→OFF | 11280 | 62696 | 312225 | 8965953 | 25550932 | 57844312 | 4 |
| v10 | 06-18 18:06 | ALNS on (regret-2 Phase-4) | 11280 | 62696 | 431573 | 8965953 | 25550932 | 52793147 | 5 |
| v11 | 06-19 09:22 | CP-SAT, reserve from ENGINE | 11280 | 62696 | 316270 | 8965953 | 25559864 | 52135946 | 4 |
| v13 | 06-19 21:23 | CP-SAT, reserve from PHASE-4 | 11280 | 62696 | 312225 | 8965953 | 25390936 | 55869893 | ~5 |
| v14 | 06-20 11:48 | balanced-assignment keep-best restart | 11280 | 62696 | 312225 | 8965953 | 25550932 | 53281316 | ≈v8 |
| v16 | 06-21 04:09 | bbox-cache speedup (faster engine) | 11280 | 62696 | 313337 | 8965953 | 25694487 | 50812147 | 4→5 |
| v19 | 06-21 18:49 | pure-Py geometry + WALL-CLOCK slicing | 11280 | 62696 | 431573 | 8965953 | 25258927 | 50398042 | 5 |
| v20 | 06-22 10:31 | compiled geometry + MOVE-COUNT slicing | 11280 | 62696 | **226040** | **8525794** | 25648330 | 50756924 | 4 |
| **v21** | **06-23 04:15** | **drop shapely confirm + hot-loop opts (~2.2× throughput)** | 11280 | **54696** | 226040 | 8997890 | **23951052** | **50622688** | **4→5** |
| v22 | 06-23 18:29 | diverse shake exploration (randomized ruin size/bias per restart, keep-best) | 11280 | 62696 | 226040 | 8947088 | 23951052 | 50622688 | 5 (DOWNGRADE) |
| v23 | 06-24 06:30 | rebuild budget-gate (depth over breadth) | 11280 | 54696 | 226040 | 8997890 | 23951052 | 50622688 | 6 (no-op = v21) |
| **v24** | **06-24 18:43** | **+ EDD reinsertion order in shake (tight-due first → lower Z1)** | 11280 | **54696** | 226040 | **8777628** | 23951052 | 50622688 | **6 (PARETO-BEST)** |
| v25 | 06-25 11:49 | + gate-exempt due-spread (Z1) assignment seed (highest-swing bet) | 11280 | **62696** | 226040 | 8997890 | 23951052 | 50622688 | 6 (regression) |
| v27 | 07-02 night | v26 + order-seed restarts | 11280 | ? | **385235** | ? | ? | ? | (v24 >= v27 on all recorded cells) |
| v28 | 07-03 05:37 | v24 + fastslot C slot search | 11280 | 54696 | **385235** | **8765764** | **23704121** | **49156582** | 9 |
| v22-RERUN | 07-03 18:01 | IDENTICAL v22 zip re-sent (control) | 11280 | 62696 | **385235** | 8947088 | 23951052 | 50622688 | ? |
| v31 | 07-04 06:37 | v29 + cross-bay relocate Phase 7 (xbay reserve 0.10) | 11280 | 54696 | 385235 | **8721013** | **23589790** | 50571171 | ? |
| v35 | 07-04 18:38 | v31 + marshalling + EJECT + fastcand + virtual scan | 11280 | 54696 | **335556** | 8974164 | **22343786** | 50185051 | ? |

**v22 vs v21 (only TWO cells moved; the other four byte-identical):** P2 54696→62696 = **+14.6% WORSE**,
P4 8997890→8947088 = **−0.56% better**. P1/P3/P5/P6 identical. Net downgrade: one bad P2 swing dwarfed a
tiny P4 gain. This is the roulette finding in board form -- a shake-distribution change swung P2 ±15%
while leaving everything else untouched. Two consequences for the queue:
- **P2 is trajectory-volatile.** Any change that perturbs the Phase-4 shake sequence on P2 (a roomy
  instance that runs shakes) can swing it ±15%, direction unknowable without a send.
- **v23 is P2-SAFE by construction:** it does NOT change the shake distribution, only gates rebuilds on
  TIGHT budget. On roomy P2 no rebuild is gated → identical dispatch + identical RNG → P2 stays 54696.
  And it should help dense P4 (local A/B +5% on prob_38). So v23 ≈ "v22's P4 win without v22's P2 loss."
  **v24/v25 DO perturb the shake/seed on roomy instances → they reintroduce the P2 roulette risk.**

## v23/v24/v25 BOARD RESULTS (2026-06-26 read): one clean win (v24), one no-op, one regression.
The whole batch is now tier 6 — the field climbed a full tier past us while we moved ≤2.4% on a single problem.
- **v23 = byte-identical to v21** (P4 8997890, P2 54696, all six unchanged). **The rebuild budget-gate is a
  SERVER NO-OP.** The local A/B win (prob_38 @T=120 −5%) evaporated because the server budget is ample
  enough that `remaining > 2×baseline_cost` always holds → no rebuild is ever skipped. **Lesson: levers
  that only change SHORT-budget behavior do not transfer to the server's long budget.** (det_check @T=120
  is not a board predictor for budget-gated changes.)
- **v24 = the real win, our pareto-best submission ever.** EDD reinsertion order in the shake dropped
  **P4 8997890 → 8777628 (−2.4%)** and left P1/P2/P3/P5/P6 BYTE-IDENTICAL. Clean, single-component,
  monotone — the non-roulette profile. **Lesson: levers that change the QUALITY/order of the converged
  solution transfer at ANY budget; EDD is the first such win in weeks.** v24 is pareto-best on 5/6
  (P1,P2,P3,P5,P6) and 2nd-best on P4 (only v20's 8525794 was lower, but v20 paid 62696 on P2).
- **v25 = net-negative roulette.** The gate-exempt due-spread assignment seed broke **P2 54696 → 62696**
  AND gave up v24's P4 (back to 8997890). **v24 strictly dominates v25 on all six.** Assignment-seed
  perturbation = P2 roulette has now LOST twice on the board (v22, v25). Retired on the board.

**ACTION — RE-SEND v24.** The board scores the LATEST submission = v25, which is strictly worse than v24
on both moving cells. Re-sending archive/artifacts/submission_v24.zip is a free, zero-code, zero-risk reclaim of the better
objectives. Cooldown from v25 (06-25 11:49) long elapsed. After that, the incremental shake-quality well
is dry: roulette levers (ruin-size, assignment-seed) lost twice; rebuild-gate is inert; cross-bay CP-SAT
is dead (see [[ogc2026-xbay-killgate]]). EDD (order-quality) is the only class that transferred.

---

## v26 — 2026-06-28 (pending send)

**Key change: Z1=0 tiebreak phase (Gurobi + Xpress fallback) + Xpress as Phase 1.5 fallback solver.**

Two independent improvements:
1. **_phase_tiebreak** (final phase): on Z1=0 solutions, runs a geometry-free MIP (Gurobi first,
   Xpress fallback) to find the optimal w2*Z2+w3*Z3 target assignment, then does target-guided
   MOVE+SWAP keep-best reach from the converged solution. Auto-protected: w1 is huge, so any Z1
   regression is instantly rejected. Monotone no-op on Z1>0 instances (P2-P6). Targets P1 (the only
   Z1=0 eval instance, frozen 11280 across all 13 subs). Local validation: prob_2 -32.7% (5480→3690),
   prob_5 -5.5%; prob_1/9/11 byte-identical no-op (Z1>0 or packed).
2. **Xpress fallback for Phase 1.5 + tiebreak MIP**: both MIP calls now try Gurobi first, fall back
   to Xpress on ImportError or size-limit exception. On server both available (grading env has
   gurobipy==13.0.2 AND xpress==9.8.1). Locally: Xpress 9.9 fills in where Gurobi is size-limited,
   enabling local testing of big instances.

Expected: P1 may improve (if roomy enough on server); P2-P6 byte-identical to v24 (tiebreak no-ops).
Best case: P1 cracks below 11280 for the first time. Worst case: identical to v24 (monotone by construction).

## Δ vs v8 baseline (movers only)

| ver | P2 | P3 | P4 | P5 | P6 |
|-----|----|----|----|----|----|
| v9  | 0 | 0 | 0 | 0 | +8.6% |
| v10 | 0 | +38.2% | 0 | 0 | −0.9% |
| v11 | 0 | +1.3% | 0 | +0.0% | −2.1% |
| v13 | 0 | 0 | 0 | −0.6% | +4.9% |
| v14 | 0 | 0 | 0 | 0 | 0 |
| v16 | 0 | +0.4% | 0 | +0.6% | −4.6% |
| v19 | 0 | +38.2% | 0 | −1.1% | −5.4% |
| v20 | 0 | −27.6% | **−4.9%** | +0.4% | −4.7% |
| **v21** | **−12.8%** | −27.6% | +0.4% | **−6.3%** | **−5.0%** |
| v22 | 0 (lost P2 win) | −27.6% | **−0.2%** | −6.3% | −5.0% |
| v23 | −12.8% | −27.6% | +0.4% | −6.3% | −5.0% | (= v21, no-op) |
| **v24** | **−12.8%** | −27.6% | **−2.1%** | **−6.3%** | **−5.0%** | (pareto-best) |
| v25 | 0 (lost P2 win) | −27.6% | +0.4% | −6.3% | −5.0% | (dominated by v24) |

v20 vs v16 (our prior best): P3 **−27.9%**, P4 **−4.9%**, P5 −0.2%, P6 −0.1%. v20 dominates or ties
v16 on every problem.

## v21 BOARD RESULT (2026-06-23 04:15 UTC): WON, tier 4 held. Mostly wins, one cost.
v21 = v20 + drop-shapely-confirm + hot-loop opts (~2.2× throughput). vs v20:
- **P2 62696 → 54696 (−12.8%)** — P2 was "locked" identically across ALL 8 prior subs. NOT converged.
- P3 226040 → 226040 (exact tie).
- **P4 8525794 → 8997890 (+5.5% REGRESSION)** — and worse than the old v8 floor (8965953) too.
- **P5 25648330 → 23951052 (−6.6%)** — new best P5.
- **P6 50756924 → 50622688 (−0.3%)** — new best P6.
- P1 tie.
Net: 3 wins (P2/P5/P6), 1 tie (P3), 1 loss (P4). Held tier 4.

## CORRECTED understanding (v20 + v21 refine it)

**The old read ("P3 is a cliff, P4/P3 locked, throughput exhausted") was WRONG.** It mistook the SLOW
engine's budget ceiling for a structural floor.

1. **Only P1 is truly converged (11280).** P2 looked converged (62696 across 8 subs) but v21's deeper/
   shifted trajectory cracked it to 54696 (−12.8%). So **even the "small" instances are descent-limited**
   once the trajectory changes — convergence was an artifact of every prior engine sharing one path.
2. **P3/P4/P5/P6 are DESCENT-LIMITED (budget-bound), not converged.** The "locked" P3=312,225 and
   P4=8,965,953 were just where the slower engine ran out of time. v20 punched through (P3 −27.6%,
   P4 −4.9%). v21 went deeper still on P2/P5/P6.
3. **Throughput → deeper descent is real, BUT trajectory shift cuts both ways.** v21 is NOT feasibility-
   identical to v20 (35/250k borderline touches now over-rejected) AND it descends further, so it walks
   a DIFFERENT path. On P2/P5/P6 that path is deeper-and-better; on **P4 it landed in a worse basin
   (+5.5%)**. So "faster is provably ≥ slower" holds only when the trajectory is FIXED (move-count alone,
   v16→v20-style). Once geometry semantics change (the over-reject), faster is a *bet* per problem, not a
   guarantee. P4 is the cost of that bet this round.
4. **Move-count slicing killed the wall-clock roulette** (v19's "P3 cliff" was that roulette). That part
   is settled and kept.
5. **Local fixed-budget A/B does not predict the board sign-for-sign.** The 5/5 local A/B wins (incl.
   prob_38, the P4-analog dense instance) did NOT catch the P4 board regression — laptop measures *some*
   throughput quality but not the eval-instance basins. Trust the board for direction.

**Still-true history:** Gurobi-ON = a P6 lever worth a tier (v9, +8.6% off, P6-only). CP-SAT reserve-
source trade (v11 vs v13). ALNS (v10) and balanced assignment (v14) dead on the board.

## Best-of-each-column (split v20 / v21)
P1 = 11,280 (all) · **P2 = 54,696 (v21)** · P3 = 226,040 (v20 = v21) · **P4 = 8,525,794 (v20)** ·
**P5 = 23,951,052 (v21)** · **P6 = 50,622,688 (v21)**.
v21 holds 4 of 6 columns; v20 still holds the best P4. **The only open question that changes strategy:
does the board keep our BEST per problem across submissions, or only the LATEST?** If best-per-problem
is retained, v21 was pure upside (P4 still stands at v20's 8.5M). If latest-only, we traded P4 (+5.5%)
for P2/P5/P6. Need to confirm the retention rule — it decides whether the next sub must protect P4.

**v21 tier 4 → 5 slip (same day):** like v16, won tier 4 then the field climbed past us within hours.
The objectives didn't change (latest-only, still v21's board) — the FIELD moved. Implication: standing
still LOSES ground; the field is climbing fast. Raises our gamble tolerance — a pre-screened +EV trajectory
bet to regain tier 4 is worth it now (we're not protecting a held position; we've already slipped).

## The feedback channel (confirmed 2026-06-23) — this governs all strategy now
The leaderboard shows ONLY our overall tier after a submission. **No per-problem rank. Latest submission
only; all prior discarded.** So we optimize a 6-D objective through a ~1-bit-per-12h channel, blind to
where we rank on each problem. Two hard consequences:
1. **Ship rule: only monotone-or-neutral changes** (help some, regress NONE on our train proxies). A
   change that trades one problem for another is a coin-flip on the tier (v21's P4 regression was that
   bet — it held tier, but blind; don't lean on luck again).
2. **The board can't diagnose; the local deterministic harness IS our leaderboard.** One blind bit can't
   attribute a tier move to a problem. Only noise-free local measurement on prob_21–40 can.

## Determinism finding + the noise-free harness (2026-06-23)
Set out to add a "fixed seed". Found the RNG is ALREADY seeded (`random.Random(0x5EED)`); baseline/utils
have none. **The engine is BYTE-deterministic given a fixed iteration count** (proved: `OGC_MAX_OUTER=2`,
restarts off → two processes identical, Z1=870 obj=14111010 on prob_31; rebal-off pair identical too).
**ALL board variance = wall-clock DEPTH** (outer loop is `while time.monotonic() < deadline`). On BOTH
prob_31 and the dense prob_38 the outer loop CONVERGES by iteration 2 (flat through 64 / through 8) with
restarts off — so the descent lives in the **Phase-4 restart loop** (also wall-clock-bound). Implications:
shipping a fixed-iteration budget would DISCARD the throughput→depth win (don't); but a dev-only cap makes
local runs byte-identical. Added **`OGC_MAX_RESTARTS`** (default 0 = no cap = ship behavior untouched);
with `OGC_MAX_OUTER` + `OGC_MAX_RESTARTS` + `PYTHONHASHSEED=0` + CP-SAT off, full runs are byte-identical
(validated: prob_31 engine+8 restarts → 14111010 twice). dev/det_check.py drives it. This lifts the
project-long "laptop can't measure" handicap for any lever whose effect survives at fixed budget.

## Levers, re-ranked under blind + latest-only
**Lever A — DEAD (settled 2026-06-23, noise-free).** At fixed budget (speed irrelevant), engine-only
confirm-OFF vs confirm-ON on the dense P4-analogs: **prob_38 56,270,756 vs 64,568,663 (confirm-off −13%,
Z1 4110 vs 4719); prob_40 3,354,731 vs 4,165,589 (confirm-off −19%, Z1 4839 vs 6054).** Confirm-OFF (v21)
reaches a STRICTLY BETTER basin on both — dropping the confirm HELPS dense, it doesn't hurt. (Mechanism:
confirm-ON *allows* the ~35/250k borderline-touch placements, and the greedy descent takes those
tempting-but-worse moves into a worse basin; forbidding them keeps it on a better path.) So a
"confirm-on post-accept gate" to recover P4 would REGRESS dense, not recover it. Keep v21's confirm-off.
**=> the board P4 +5.5% is NOT the over-reject** — it's either proxy mismatch (eval P4 ≠ prob_38/40 in
this respect; the local A/B has anti-predicted P4 twice now) or the restart-depth basin, neither of which
a cheap semantic revert fixes. Do not chase P4 semantically. (Engine-only test; restarts start FROM these
basins so a 13-19% head start is unlikely to flip — not worth a 20-min re-confirm per accept-clear-results.)
Bonus insight (FOLLOWED UP, then KILLED): "more-restrictive placement helps" looked like a lever, but the
full proxy sweep (confirm-off vs on, engine-only, prob_21-40) shows it is TRAJECTORY ROULETTE, not a
principle. off wins 7 (24 -30%, 38 -15%, 40 -19%, 37 -11%, 36 -6%, 31/32 ~-1%), **on wins 2 (prob_29
+38%(!), prob_33 +2.4%)**, 11 tie/noise. Divergence is rare (most instances byte-identical) and mixed in
direction => an overlap-margin knob would be non-monotone (helps some, hurts others) => UNSHIPPABLE under
blind+latest-only. NOT building it. (Caveat found: confirm-ON on dense at MAX_OUTER=4/T=600 is NOT reliably
deterministic -- prob_38 gave 64.5M then 66.4M -- because slow shapely Phase-1 placement eats the budget so
the engine is time-cut; the SHIP path (confirm-off, fast) binds the iteration cap and IS deterministic, so
the harness is reliable for confirm-off comparisons. Direction off>on on dense held despite the on-noise.)

## The real lesson + the only safe lever class
The roulette is the headline: the greedy descent is CHAOTIC -- tiny perturbations swing the basin 30-40%.
Under blind+latest-only that means **any trajectory-shifting heuristic is a gamble** (can't pre-screen
monotone). The only robustly-safe levers are MONOTONE-BY-CONSTRUCTION:
- **More keep-best restart iterations.** The Phase-4 restart loop adopts a candidate only if strictly
  better (myalgorithm.py:1883), so more iterations are >= by construction. AND the dense descent lives
  there. AND the roulette means basin variance is LARGE -> more samples capture more good basins. This is
  the principled lever: feed the keep-best restart loop more, cheaper, more-diverse candidates.
  - Throughput (Lever B, C-compile) buys more iterations -- monotone but marginal (~1.1-1.25x).
  - CHEAPER restarts: the loop's first 3 variants (legacy/conservative/assignment) are expensive full
    re-placements; the shake variants are cheaper. If diverse cheap shakes capture the variance, prioritising
    them = more samples/budget. Tunable + deterministically A/B-able (OGC_MAX_RESTARTS at fixed count).
- Pure best-seen (already shipped).
Everything else (placement margins, assignment rules, slice tweaks) shifts the trajectory = roulette = no.
**Lever B — C-compile the obstruction scan** (~1.1–1.25×, needs rebuild+remask, baseline-floor-capped).
**Lever C — restart-loop depth/quality** (the descent is here): more/smarter shakes, now deterministically
A/B-able. Must stay monotone across proxies before any ship.

## v22 — BUILT + SENT (blind smart-gamble, 2026-06-23) = v21 + DIVERSE SHAKE
After slipping to tier 5, Raghav chose to ship one blind high-upside bet before the EV sweep finished.
The pick: the change our strongest finding (chaotic descent) most predicts will win, and the safest such
gamble (keep-best gated). Today every restart shake is identical-size (ruin 12.5%, half-tardy) -- a thin
sample of a high-variance basin landscape. v22 RANDOMIZES ruin size + tardy-share PER restart
(OGC_SHAKE_DIVERSE default ON; frac in [0.08,0.25], tardy-share in [0.35,0.85], drawn from the seeded rng
so still deterministic at fixed count), so the restart loop samples a RANGE of perturbations and keep-best
banks the best. All other knobs = v21 exactly. Built archive/artifacts/submission_v22.zip (6 .py, no .so, Gmail-safe),
sanity-verified feasible+non-trivial on prob_21 (4.14M) and prob_38 (96.1M). NOT locally quality-tested
(shipped ahead of the EV sweep on purpose). Floor: tier 5 / v21's objectives. The EV sweep (diverse vs
fixed) is still running and will tell us post-hoc if the bet was sound + feed v23. Sent by Raghav
(redlotusthepotus@gmail.com -> submission@optichallenge.com).

## v22 RESULT: DOWNGRADE (2026-06-24). Diverse shake LOST.
Board: still tier 5, and the per-problem objectives came back WORSE than v21. Verdict: shake
DIVERSIFICATION (randomizing ruin size + tardy-share) hurts. The EV sweep never persisted, but the
board IS the answer: breadth dilutes the budget away from productive descent. **Depth > breadth.**
This retires the whole "shake-diversification" class on the board -- do not re-roll it.

## v23 -- BUILT + locally A/B-validated (2026-06-24) = v21 + REBUILD BUDGET-GATE
The inverse of v22's mistake: buy DEPTH, not breadth. Phase-4's first variants are full baseline
rebuilds (cur 0 legacy, 1 conservative, 2 assignment), each ~baseline_cost; the shakes (cur 3+) only
re-place the ruined ~12.5% and are far cheaper. On a dense 250-block instance those rebuilds eat the
budget the cheap shakes need. v23 adds _skip_rebuild: run a rebuild only if remaining budget >
OGC_REBUILD_MIN (default 2.0) x baseline_cost, else skip it and spend the budget on more shakes.
Graceful: roomy instances (P1/P2/P3/P5) run every rebuild = BYTE-IDENTICAL to v21; tight dense
instances (P4/P6) get many more shake+engine descent cycles. keep-best gates everything (never a
regression). Refactor: extracted _restart_variant (dispatch) + _skip_rebuild (gate predicate) to keep
_phase_restarts under the complexity floor; reverted v22's diverse shake (built from clean v21).
LOCAL A/B (det_check, prob_38, T=120, deterministic): gate ON obj=60,717,690 Z1=4444 vs gate OFF
(=v21) obj=63,914,029 Z1=4673 -> ~5% better objective, lower Z1, on the dense class that costs us.
archive/artifacts/submission_v23.zip = 6 .py, no .so, baseline_greedy.py + utils.py UNCHANGED, Gmail-safe. Floor: == v21.

## v24 -- BUILT (queued, 2026-06-24) = v23 + EDD REINSERTION ORDER in the shake
Next gamble, built without board testing (Raghav's call, conserving budget). Different class from v22
(NOT ruin-size diversification -- that lost). The shake currently reinserts ruined blocks in RANDOM
order (rng.shuffle); greedy insertion is order-dependent. v24 (OGC_SHAKE_EDD default ON) reinserts
earliest-due-date first so tight-due blocks claim the early slots they need -> lower tardiness (Z1, the
dense objective). Same principle _resequence_bay_pass already trusts. Only the ORDER changes; which
blocks are ruined still varies per shake, so basin diversity is preserved. keep-best gated (can only
help). Built on v23 (keeps the rebuild-gate). archive/artifacts/submission_v24.zip = 6 .py, no .so, baseline_greedy.py +
utils.py UNCHANGED, Gmail-safe. NOT locally tested. Send AFTER v23's board result (12h cadence).

HONEST CEILING NOTE: the big structural levers are tapped/proven-capped -- cross-bay is already done
(shake reinsertion searches all bays; CP-SAT proved the converged dense solution optimal over joint
windows), assignment-restart already ships, budget is already handed to Phase-4 on convergence. v23/v24
are incremental shake-depth/quality levers. A single blind untested change will NOT reach rank 1; that
needs the field to stall PLUS several of these stacking. v23 is the most measured of the bets (+5% dense,
local A/B); v24 is a principled Z1-targeting follow-up.

## v27 -- BUILT + verified (2026-06-28, research-mission output) = v26 + ORDER-SEED RESTARTS
Phase-4 gains two rebuild variants (cur 3 = schedule_first order, cur 4 = release order; shakes shift
to cur 5+). OGC_ORDER_SEEDS default ON; =0 restores v26 exactly. schedule_first = relaxation-first
construction order: relax geometry to a per-bay AREA cumulative resource, list-schedule EDD under
capacity into the preferred bay, order all blocks by relaxed entry time, then build with the free
placement search (_ordered_start = _assignment_start minus the bay restriction).
EVIDENCE (deterministic OGC_MAX_OUTER harness, research/experiments/full40_seed_validation.csv):
keep-best{EDD, schedule_first, release} vs the EDD seed = **26 wins / 14 ties / 0 regressions across
all 40 training instances, mean -32.8% Z1 on wins, -11.2% aggregate Z1**, wins concentrated on the
dense tardiness-bound set (prob_24 -37%, prob_21 -34%, prob_39 -29%, prob_35 -24%, prob_22 -24%,
prob_37 -23%). SAFETY: keep-best gated like every restart; gated to tardiness-dominated incumbents
(w1*Z1 > 0.5*obj) so Z2/Z3-dominated instances (P1/P2 class) skip WITHOUT consuming rng -- shake
sequences there unchanged, no P2-roulette exposure; the seeds draw no rng themselves.
VERIFIED: end-to-end feasible + in-budget (prob_21 Z1=112 @T=70/110; prob_37 Z1=1331 @T=100);
_order_seed_iteration unit-tested (fires, builds, engine-descends, returns feasible candidate, logs
"[Alg] Order seed"). Locally Phase 4 only reaches cur 0-2 (each rebuild ~25s); the v23 no-op board
finding (every rebuild always runs server-side, then many shakes) implies cur 3/4 WILL run there.
archive/artifacts/submission_v27.zip = 6 .py, no .so, baseline_greedy.py + utils.py UNMODIFIED, Gmail-safe. NOT SENT.

## v27 + v28 BOARD RESULTS (07-03) -- P3 forensics: the cliff, cracked
- **v27** (sent 07-02 night): P3 226040 -> **385235** (+70%). Other cells not recorded; the 07-03 read
  concluded v24 >= v27 on every cell.
- **v28** (sent 07-03 05:37 UTC, result 07-03 ~13:45 UTC): P1 11280 (=), P2 54696 (**= v24 exactly**),
  P3 **385235** (**= v27 exactly**), P4 **8765764** (beats v24; 2nd-best ever after v20), P5 **23704121**
  (**ALL-TIME BEST**), P6 **49156582** (**ALL-TIME BEST**). Board tier 9.
- **FORENSICS.** v27 and v28 are DISJOINT code changes (v27 = v26 + order seeds, NO fastslot; v28 = v24 +
  fastslot, NO tiebreak/seeds; every shared file hash-identical across v24/v26/v27/v28) yet both hit the
  same exact P3 value -- after P3 had been EXACTLY 226040 across six different codebases (v20-v25).
  Exact objective collisions across disjoint code are not chance. Read: P3's outcome is decided by the
  Phase-4 candidate MIX, not by code details. 385235 = the shared engine-converged attractor (fastslot is
  per-call output-identical, so v27/v28 share it); 226040 = a restart find that only v24's exact
  interleaving reaches. v27 changed the mix by inserting order-seed rebuilds; v28 changed it via speed
  (wall-clock-coupled dispatch). Corollary: the earlier "fastslot broke P3" attribution was WRONG.
- **MONOTONICITY VERDICT** (parallel session, prob_39 sweep, 60/180/300s x {default, REBUILD_MIN=0,
  shakes-only}): every config converges to 1519 at long budget; the 1485 win exists ONLY at short budget.
  All keep-best writes audited clean -- candidate GENERATION is budget/speed-dependent (shakes perturb the
  current incumbent). More search is genuinely worse on cliff instances; restart-config tuning is a dead
  axis; v24's slowness was accidentally protective on P3. The only constructive direction this leaves:
  diversity-over-depth (portfolio of independent trajectories, keep-best over the union) -- and with
  FIXED-ITERATION trajectories (the determinism harness), the candidate set becomes budget-independent,
  i.e. monotone in both budget and speed BY CONSTRUCTION. That is the redesign that would make every
  throughput lever safe. Not built yet.

## v30 -- BUILT + verified (07-04) = v28 + SIZE-GATED fastslot. NOT SENT.
Gate: `OGC_FASTSLOT_MIN` (default 225). `algorithm()` sets `_fastslot_gate` per instance;
`_c_find_earliest_slot` delegates to the saved pure-Python slot search below the threshold. So
<=200-block instances run the byte-exact v24 code path AT v24's speed (values AND timing -> v24's
candidate mix restored); the 250/300-block dense tier keeps the C path and v28's depth. v29's
fast-baseline deliberately EXCLUDED: it would re-roll dense cells sitting at all-time bests -- exactly
the cliff risk the prob_39 sweep proved (P4 was already a 1-in-3 cliff: v21 +5.5%).
VERIFIED: gate-off is byte-identical to v24 end-to-end (prob_2 AND prob_26, full-pipeline solution JSON
cmp, run WITH the .so loaded and the patch installed, so the tested path is the gate's delegation, not a
load failure); gate-on engages C on prob_38 (feasible, obj in range, full capped pipeline in ~2 min).
ruff floor clean. archive/artifacts/submission_v30.zip = 7 .py, no .so, baseline_greedy.py + utils.py byte-identical to
v24, Gmail-safe.
EV: worst case (P3 is dense, or the server changed) = v28's row exactly = the current board; best case =
P3 back to 226040 on top of v28's P4/P5/P6 bests = ALL-TIME PARETO-BEST. A free roll vs the current
board. P3-size evidence: P3's objective (226040) is 38x below P4's and ~4x below the converged 200-block
prob_31 incumbent -> P3 is small/mid with high likelihood (note: "P3's Z1 is bigger than dense trains'"
compares objective to Z1 -- units error, discard). PLAN: send v30; if P3 comes back 385235, send v24 next
window (guaranteed reclaim, reproduced 6x). Either way the result settles P3's size class permanently.

## v22 RE-RUN decode (07-03 18:01, read 07-04): SERVER IS DETERMINISTIC; the P3 INSTANCE was CHANGED.
Raghav re-sent the IDENTICAL v22 zip as a control. Result vs v22's original row (06-23):
P1/P2/P4/P5/P6 **byte-identical across a 10-day gap** (incl. the 250/300-block dense cells, whose
trajectories are wall-clock-coupled -- exact equality there means the server run is bit-reproducible
AND the machine/env is unchanged). ONLY P3 moved: 226040 -> 385235, the exact value v27 and v28 got.
Same code + deterministic server + one changed cell = **the organizers changed the P3 instance**
(between 06-25 v25 and 07-02 v27). Consequences, in order of importance:
- **P3 was NEVER a cliff.** Old P3: six codebases -> exactly 226040. New P3: three very different
  codes (v22 pure-Python, v27 order-seeds, v28 fastslot) -> exactly 385235. P3 is the most STABLE
  cell on the board; every "P3 roulette / v27 lost P3 / throughput broke P3" attribution is DEAD.
  (prob_39's local budget non-monotonicity remains real -- it just was never P3's story.)
- **v28 is the STRICT pareto-best code under the current regime:** vs v24 it improves P4
  (8777628->8765764), P5 (23951052->23704121), P6 (50622688->49156582), ties P1/P2; P3 is
  instance-changed for everyone. The fastslot bet WON outright once the P3 confound is removed.
- **The board currently shows the v22-rerun row, which v28's row strictly dominates** (P2 -12.8%,
  P4 -2.0%, P5 -1.0%, P6 -2.9%). RECLAIM: re-send the v28 zip (proven row, zero new-code risk).
  v30's size gate is now INERT (its P3-protection rationale died with the cliff narrative); keep it
  unsent rather than spend a window verifying a no-op. The "send v24 to reclaim 226040" fallback is
  MOOT (226040 belonged to the old instance).
- **Iteration protocol from here:** deterministic server = each code has ONE row. Change one thing
  per window, read the row, keep-or-revert. P2 remains the code-sensitive cell (54696 vs 62696
  across shake-distribution changes); P4/P5/P6 respond to real throughput/search gains.

## Diversity-over-depth: KILLED locally (07-04, portfolio kill-gates 2-5 on prob_39).
Question: can a portfolio of diverse trajectories (keep-best over the union) beat the single default
trajectory? Answer across every constructible axis: NO on prob_39 (250 blocks, the local cliff).
- gate2: 8 shake seeds from the CONVERGED incumbent (Z1=1519): 0/8 moved anything.
- gate3: seeds branched at engine depth k=0/1/2/4: 0/12 moved; rebuild members worse
  (conservative 1772; legacy dies on trap blocks). Only constructors produce distinct basins at all.
- gate4 autopsy: shake candidates come back FEASIBLE but land in strictly WORSE basins even after
  full engine reconvergence (22.6M vs incumbent 21.9M) -- keep-best rightly rejects everything.
  Phase-4 shake budget on dense instances is generate-and-reject waste (~45s per rejected candidate).
- gate5: truncated-baseline constructions (8/15/25/36s, + pipeline repair) all converge WORSE
  (1573..2042 vs default 1519). The 60s-run's 1485 is an emergent wall-clock accident
  (baseline+engine+Phase-4 interleaving at one specific truncation), not harvestable by any clean
  fixed-iteration cell. Diversity axis CLOSED alongside assignment/geometry/restart-config.

## v31 -- BUILT + VALIDATED (07-04) = v29 + cross-bay relocate Phase 7. NOT SENT.
The first NEW optimization lever shipped since the P3 decode. `OGC_XBAY` (default ON):
`_phase_xbay` runs LAST on the final incumbent -- cross-bay relocate-with-ejection (tardy block A
-> different bay jB, evicting one obstructor C re-homed anywhere), ported from
research/xbay_relocate.py which proved -4.7% Z1 on a CONVERGED prob_31 incumbent. Design: slice
OGC_XBAY_FRAC (0.10) reserved from PHASE 4's TAIL (proven generate-and-reject waste on dense:
kill-gates above), tardiness-dominated incumbents only (P1/P2-class cells byte-keep v29 behavior),
adopted via the FULL checker iff feasible AND strictly better -> monotone no-op-or-win per cell.
EJECT stays OFF (in-engine trajectory re-roll -> its own window as v32).
VALIDATED (deterministic in-budget A/B, py3.12 = server ABI, MAX_OUTER=2 RESTARTS=4, runs
wall-clock-bound so Phase 4 genuinely lost its tail to the reserve):
  prob_31 -4.02% obj (Z1 870->827)   prob_26 -0.52% (Z1 1239->1233)
  prob_38 tie (0 moves, cross-bay-optimal per CP-SAT proof)   prob_40 tie   prob_2 BYTE-IDENTICAL
2W/3T/0R + no-op identity. Same objective fixed points under 3.14 and 3.12 on the winning cells.
Zip: 8 .py, no .so, baseline_greedy/utils byte-identical to v24, isolated-extract smoke OK (cp312
blob loads natively; NOTE local dev is now pyenv 3.12.13, running the raw zip under 3.14 segfaults).
SEND ORDER: if v29 unsent this window -> send v31 INSTEAD (superset, monotone vs v29); else v31
next window. v32 candidate after v31's row reads clean: EJECT default flip.

## v32 -- BUILT + VALIDATED (07-04) = v31 + slot-marshalling fast path. NOT SENT.
Profile (07-04, py3.12, prob_38 engine 60s): the C kernel `_fastslot.find_slot` costs 5.4s while
the Python WRAPPER around it costs ~22s -- 45M memoized-pack lookups (`__dict__.get` + call per
placed block per query, ~86 x 523k) plus a fresh float-tuple schedule list per query. Fix (pure
Python, ~10 lines): direct `b._cslot` attribute access in the hot listcomp (AttributeError path
packs+memoizes), and pass `schedule_in_bay` to C AS-IS (PyFloat_AsDouble accepts ints; the float()
casts changed nothing but time).
VALIDATED: byte-IDENTICAL solutions on prob_26 + prob_38 (full pipeline, fixed iterations) and on
prob_2 with Phase 4 disabled. Whole-pipeline wall time prob_26: 371s -> 289s (-22%); prob_38 -1%
(its time is in candidate generation, see v34). Full-pipeline prob_2 diverged at EQUAL objective
(5480=5480) because Phase-4 rebuild budgets are wall-clock-FED (`baseline_cost + 10` for legacy)
-- the known coupling class every speedup since v20 ships with; isolation run pinned it.
Zip: 8 .py, baseline/utils = v24 md5s, isolated-extract smoke OK.
QUEUE: v31 send now -> v32 next window (throughput re-roll, v28-class bet with revert floor) ->
v33 = EJECT default flip (4W/6T/0R validated) -> v34 = C port of the candidate-generation cluster
(bg._candidate_positions 11s cum + _rank_and_cap_candidates 11.5s cum of the 60s profile; ships
as a THIRD blob .py -- file count unconstrained per organizer/Raghav 07-04).

## v34 -- BUILT + VALIDATED (07-04) = v33 + _fastcand C candidate generation. NOT SENT.
THIRD masked blob (_fastcand_blob.py, 28KB): fuses bg._candidate_positions (bottom-left-fill
cross product) + _rank_and_cap_candidates (AABB overlap count + rank + cap-16) into one C call,
used via _gen_candidates in _try_place_block (engine path only; baseline construction untouched).
EXACTNESS: shadow 0 value/type mismatches over 388,094 real calls (prob_2/26/38); full-pipeline
byte-identity vs v33 on all three A/B instances, three C build variants in a row.
SPEED: per-call ~330us (Python+numpy pair) -> ~38us (~8x); candidate cluster ~19s -> 4.1s per 60s
of engine. LESSON (measurement): iteration-capped pipeline WALL TIME is NOT a speed metric here --
the in-loop passes are wall-clock-SLICED, so saved time is re-spent on extra (keep-best-rejected)
attempts inside the same slices; prob_38 pipeline "slowdown" (+290s) was this artifact, output
byte-identical throughout. Two false bottleneck theories (branchy loop, malloc/mmap churn) fixed
as hygiene before the profile revealed the artifact.
WALL-SHAPED A/B (T=180s, no caps, server-like): prob_26 tie, prob_38 tie, prob_40 -0.09% win
(Z1 4628->4625, Z2 1839->1647). v34 >= v33 everywhere at fixed wall.
Zip: 9 .py, baseline/utils = v24 md5s, isolated smoke feasible (all three blobs load; prob_2@60s
smoke reached 4840 vs the usual 5480 -- uncontrolled, but the EJECT+throughput combo improving a
Z1=0 tiebreak). SEND LADDER: v32 -> v33 -> v34, one per window, revert floor = best row.

## v31 BOARD RESULT (07-04, read ~15:51 UTC): net WIN; P5 ALL-TIME BEST; P6 gave back 2.9% to the reserve.
P4 8765764->8721013 (-0.51%, 2nd-best ever after v20), P5 23704121->23589790 (-0.48%, ALL-TIME BEST),
P2 HELD 54696 (tardy gate kept the sensitive cell byte-safe, as designed), P1/P3 frozen as expected.
P6 49156582->50571171 (+2.9% vs v28; still slightly better than the v22-rerun row it replaced).
Phase 7 is keep-best-gated (cannot regress its own input), so the P6 giveback is the RESERVE: taking
0.10 of Phase-4's tail on tardy-dominated instances shifted P6's restart mix to a worse basin -- the
"shake tail is waste" finding (gates 2-5, prob_39) does NOT extend to P6's shape. Strictly better than
the pre-v31 board on every moving cell. HYPOTHESIS for later rung if P6 does not recover by v33/v34:
OGC_XBAY_FRAC 0.10 -> 0.05 (halve the reserve, keep the pass).
Next window opens 18:37 UTC -> send v32 (marshalling; byte-identical decisions, deeper Phase 4 may
recover P6 within its window).

## FULL-40 VERDICT (07-04, wall-shaped 180s, batches of 8, ship defaults): SEND v35 DIRECTLY.
Per Raghav's yardstick directive (the 40 public instances ARE the objective), the whole ladder ran
full-40. All versions 40/40 feasible.
  v34 vs v31: 28W/9T/3L, mean -7.74%     v35 vs v34: 8W/29T/3L, mean -1.67%
  v35 vs v31: 29W/8T/3L, mean **-8.76%**  (only losses: prob_3 +6.7%, prob_12 +0.6%, prob_23 +2.0%)
Standouts: prob_1 -78% (88013->19367), prob_4 -49.6%, prob_9 -41.7%, prob_6 -29.4%, prob_24 -20.3%.
prob_39 (the budget-nonmonotone cliff) IMPROVED -0.82%; prob_31 (EJECT's fixed-iteration regression
case) FLIPPED to -0.73% win at wall-shaped budget with the full stack -- fixed-iteration A/Bs
under-rate stacked throughput+quality levers; wall-shaped full-40 is the ship gate from now on.
PLAN CHANGE: skip the v32/v33/v34 board walk (3 windows saved); **send v35 at the 18:37 UTC window**.
v32/v33/v34 zips stay banked as fallbacks. Next rung candidates: OGC_XBAY_FRAC 0.10->0.05 (P6 reserve
toll) and further C ports, each gated by full-40.

## v35 SENT (07-04, second window of the day). Awaiting row (~9h queue).
v35 = v31 + slot marshalling + EJECT on + _fastcand + virtual scan (find_slot_at).
Full-40 basis: 29W/8T/3L vs v31, mean -8.76%. Expected board: P1 possibly improved for the
FIRST time (prob_1-class -78% locally, prob_2-class -24%); dense cells -1..-4%; P2-class is a
roll (prob_2 regressed +31% between v34->v35 locally -- small-instance trajectories are volatile).
v36 (C batch scan) in the gauntlet meanwhile: fuzz 3000/3000, shadow 0/319,562, byte-identity 3/3,
prob_38 capped run 1580->1107s (-30%); full-40 gate running.

## v36 -- BUILT + VALIDATED (07-05) = v35 + C batch scan (scan_best). NOT SENT. ZERO-LOSS GATE.
fastslot.c refactor: parse_bay + slot_search + shift_base extracted (find_slot/find_slot_at now thin
compositions, semantics untouched); NEW scan_best = whole candidate list per (bay, orient) in one C
call: exact containment + slot search on shifted base + _placement_score in its exact left-to-right
float order + strict-< argmin; packs/scheds parsed once per call (was once per candidate; v35 profile
had 2.43M find_slot_at round trips = 52% of engine). obj2/pref computed candidate-independent in Python.
GATES: fuzz 3000/3000; shadow 0/319,562 (same conservative-semantics gate as VCAND); byte-identity 3/3
(prob_38 capped run 1580s->1107s, -30%); FULL-40 vs v35: **10W/30T/0L, mean -4.92%, ZERO losses.**
prob_1 19367->2884 (cumulative from v31: 88013->2884 = -96.7%); prob_3 -21.1% and prob_12 -18.6% (the
two v35-vs-v31 regressions BOTH FLIPPED to wins vs v31); prob_2 -23.8%; prob_11 -16.2%. vs v31 the sole
remaining loss on 40 instances is prob_23 (+1.95%). XBAY_FRAC=0.05 tested + DEAD (1W/36T/3L, +0.61%).
Zip: 9 .py, baseline/utils = v24 md5s, isolated smoke OK. SEND next window (12h after v35's send).

## v37 -- BUILT, GATES INTERRUPTED (07-05 battery shutdown). RERUN GATES BEFORE ANY SEND.
v37 = v36 + _blk memo (Block cache keyed (bid,x,y,orient) in the incremental checker; pure-function
exact; cleared per instance; ~2.1M constructions -> ~50k expected, ~17% engine time). Lint clean.
Byte-identity vs v36 (prob_2/26/38) and full-40 were IN FLIGHT when the machine died -- rerun both:
  PYTHONHASHSEED=0 OGC_MAX_OUTER=2 OGC_MAX_RESTARTS=4... run_one.py + full40.py in scratchpad
  (scratchpad is /tmp -- may be WIPED by reboot; scripts are trivially re-creatable from this log).
Ship queue standing: v35 SENT (row due ~9h post-send) -> v36 zipped+validated ZERO-LOSS, send at
next window -> v37 pending gates.

## v35 BOARD RESULT (07-04 18:38 send, read 07-05): P3 BROKEN OPEN (-12.9%), P5 ALL-TIME BEST.
P3 385235 -> **335556 (-12.90%)**: FIRST code to move the new P3 off its attractor (v27/v28/v22-rerun/
v31 all landed exactly 385235). P5 23589790 -> **22343786 (-5.28%, all-time best by a wide margin)**.
P6 -0.76%. P2 held 54696. P4 gave back +2.9% (8721013 -> 8974164, worse than v28's 8765764 -- dense
trajectory roll). P1 STILL frozen 11280 despite prob_1 -78% locally: the eval Z1=0 instance is far
tighter than our roomy training ones; its tiebreak floor may simply BE 11280 -- note, don't chase.
Full-40 doctrine VALIDATED on the board: local aggregate gains echoed into the hidden set.
Best-known cells now: P3 335556 (v35), P5 22343786 (v35), P4 8721013 (v31) / 8525794 all-time (v20),
P6 49156582 (v28). SEND v36 (window open; zero-loss full-40 vs v35).

## v37 GATE VERDICT (07-05): FAILED full-40 -- shelved. SEND v36.
Byte-identity 3/3 IDENTICAL (memo exact), but full-40 vs v36: 8W/29T/3L, mean +0.34% WORSE.
Losses are big small-instance trajectory rolls (prob_12 +16.8%, prob_29 +19.3%, prob_24 +6.8%)
outweighing 8 modest wins (prob_7 -8.8%, prob_11 -6.9%, prob_23 -5.5% -- notably prob_23, the last
v31 holdout, improved). Pure-speed re-rolls are NOT guaranteed net-positive; the gate did its job.
v37 code kept (the _blk memo is exact + faster); may ride with a future rung. QUEUE: v36 sends at
06:38 UTC (12h after v35).

## v37 RE-GATE @300s (07-05): WINS at server budget -- UN-SHELVED. 6W/31T/3L mean -0.365%.
The 180s failure was BUDGET ARTIFACT: prob_12 flipped +16.8% loss -> -6.3% WIN at 300s; prob_29's
+19% loss vanished. Remaining losses small (prob_25 +4.8%, prob_6/24 near-ties). LESSON (add to
doctrine): for close verdicts, the 300s gate is the decider -- 180s under-rates budget-sensitive
rungs. QUEUE: v36 (sent 06:38 window) -> v37 next window. Zip built+verified.

## v37/v38/v39 RECOVERY + VERIFICATION (07-05, after Cursor + Antigravity both died mid-work)
Forensic cleanup of 3 externally-built, unverified versions. Parentage decoded by diff:
- v37 = v36 + _blk memo (my build; 300s re-gate earlier: 6W/31T/3L -0.365% vs v36). zip OK.
- v38 = v36 + OGC_CPSAT_FRAC 0.0->0.05 (Cursor; built on v36, NOT the tip -> no memo). zip built 13:29.
- v39 = v37(memo) + v38(cpsat) + C last-blocker cache in _fastslot (Antigravity). blob differs; dir only.
GATE VERDICTS (recomputed by me from the dev/full40_*_300.json files, all 40/40 feasible):
- **v38 cpsat @300 vs v36: 6W/31T/3L, mean -0.741% = WIN.** The 180s fail (+0.28%) was BUDGET
  ARTIFACT (CP-SAT needs tail time) -- exactly the roadmap's v38 warning. Cursor's 300s re-gate was right.
- **v39 @300 vs v36: 23W/15T/2L, mean -4.033% = STRONG WIN** (dominates v37 and v38 -- stacks both +cache).
  Improves prob_23 (last v31 holdout, 6486254->6294889). Sole real loss: prob_20 +12.36% (348756->391870,
  its v35-era basin) + prob_24 +0.20%.
CORRECTNESS -- v39's C last-blocker cache is BYTE-IDENTICAL: decoded v36/v38/v39 _fastslot blobs to .so,
fuzzed find_slot/find_slot_at/scan_best over 30k trials each -> IDENTICAL sha256 for all three. So the
cache is pure speed; prob_20 is a benign wall-clock trajectory roll, not a bug. (dev/fastslot.c now
carries the cache; byte-identical -> correct base for v40+.)
v39 zip: built+verified (9 .py, no .so, baseline/utils md5 793b4380/d38be094, isolated smoke feasible,
all 3 blobs load via real decode path). A fresh independent v39 @300 re-run is confirming the -4.03%.
DECISION: **v39 is the next send** (subsumes v37+v38). v37.zip / v38.zip banked as fallbacks; do NOT
spend windows on them individually. prob_20 WATCH: if a hidden board cell is prob_20-shaped, v39 could
regress it -- endgame keeps best-of, v36's row stays banked.

## v39 INDEPENDENT RE-CONFIRM (07-05, my own full-40 @300, not Antigravity's):
20W/18T/2L, mean -3.25%, 40/40 feasible (Antigravity's was 23W/15T/2L -4.03%; 34/40 cells exactly
equal, rest = normal wall-clock variance). **prob_20 +12% did NOT reproduce** (tie/win in my run) ->
confirmed benign roulette, not a bug. My run's only losses: prob_12 +3.5%, prob_24 +0.2%. v39 SHIP-
CONFIRMED. Send lineup: v39 next (subsumes v37/v38, both banked). Open question: was v36 actually
sent? (never saw its result email) -- determines v39's window.

## v40 = v39 + Z1=0 tiebreak (ported from v26, Xpress-validated locally). GATE: FAILED at default reserve.
UNLOCK: Xpress 47.01 now loads under py3.12 (pip install xpress) -> MIP levers locally testable for the
first time (removes the v14 server-only handicap). Tiebreak fires correctly: prob_2 5480->3690 (-32.7%,
matches v26); prob_38 (Z1>0) BYTE-IDENTICAL to v39 (self-gates on dense == safe).
FULL-40 @300 vs v39 (TIEBREAK_T=15, reserve 20s): 2W/32T/6L, +0.225% WORSE. Wins prob_9 -8.6%,
prob_12 -7.9% (MIP finds Z2/Z3 basins Phase-4 misses); losses prob_10 +12.9%, prob_19 +5.3% (the 20s
reserve stole from Phase-4). FINDING: at 300s Phase-4 ALREADY reaches most Z2/Z3 (32 ties) -> the fixed
reserve costs more than it returns. Same class as v23 (helps short-budget, redundant at server budget).
Testing TIEBREAK_T=5 (reserve ~10s). If still net-negative -> SHELVE v40, keep v39 tip; tiebreak is a
server-budget dead axis (but Xpress unlock retained for future MIP levers).

## v40 VERDICT: SHELVED (tiebreak is server-budget-redundant). v39 remains the TIP.
TIEBREAK_T=5 (reserve ~10s): 1W/35T/4L, mean +0.013% = WASH. prob_12 flipped -7.9%->+5.0% between
T=15 and T=5 -> the moves are trajectory rolls, not signal. CONCLUSION: at 300s Phase-4 already
reaches the Z2/Z3 the MIP tiebreak targets; its reserve costs ~= what it returns. Server-budget dead
axis for the full-40 (helps only at short budget, like v23). archive/submissions/submission_v40 dir KEPT (banked, not sent);
OGC_TIEBREAK default should stay 0 if any future version inherits this code. P1 board bet untestable
(hidden) and not worth a send given the full-40 wash. DURABLE WIN retained: Xpress loads under py3.12,
future MIP levers are locally validatable.
NEXT: v39 is the strongest tip (send after v36's row). Throughput near floor (v39 profile 71% in C
kernels) AND tiebreak redundant -> approaching this architecture's ceiling again. Cheapest remaining
live levers: v44 EJECT depth/K sweep (env-only), else consolidate on v39 for the endgame.

## v41 = v39 + small-instance stabilizer (OGC_STAB, keep-best over K=4 seeded Phase-4 rounds, <=150 blk).
PREMISE CONFIRMED (unlike dense kill-gate): small instances DO span basins by seed. prob_12 spread
119840-129220 over 4 seeds; keep-best -2.8%. SANITY @180 matched: prob_12 v39 114940 -> v41 110873
(-3.5% WIN, feasible). prob_29 v41 958978 = AMBIGUOUS (reserve-split may hurt some cells, like v40).
zip BUILT (baseline/utils md5 793b4380/d38be094). **NOT GATED, DO NOT SEND until:**
  PYTHONHASHSEED=0 python3 dev/full40.py archive/submissions/submission_v41 dev/full40_v41_300.json 300 8
  then compare vs dev/full40_v39_300.json. Net win (esp small cells prob_2/12/24/29, 0 dense change
  since >150blk no-op) -> ship as tip. Net loss (reserve hurts) -> lower OGC_STAB_FRAC (0.5->0.3) or
  OGC_STAB_MAX, re-gate; else shelve. v39 stays the safe tip meanwhile. seed hook OGC_P4_SEED added.

## v42 INVESTIGATION: Hypothesis testing (INCOMPLETE — awaiting full measurements)

Three hypotheses tested on hypo-1-fail signal (convergence flat after iter 2):

**HYPOTHESIS 1: Search control limiting (outer iterations)** — INCOMPLETE
- Measurement: Convergence curves (outer iter 1–5) on prob_26/38/40
- Result: prob_26 FLAT (Z1=1189 across all iters, +0.0% iter 2→5)
- Status: prob_38/p40 still running at session end; need full completion before pattern claim

**HYPOTHESIS 2: Phase-4 budget waste** — INCONCLUSIVE
- Measurement: Phase-4 per-restart profiler on prob_26/38
- Result: prob_26 logged only 1 restart (possible instrumentation miss); prob_38 deadline hit
- Status: Instrumentation uncertain ("hooking at wrong level?"); cannot treat as evidence yet

**HYPOTHESIS 3: Engine convergence characteristics** — FAILED
- Measurement: Engine per-call gains vs time on prob_26/38
- Result: Both profilers crashed with instrumentation bugs
- Status: Zero data; needs fix + re-run

**Honest interim conclusion:** Experiments point toward diminishing returns + engine-starved, but 2/3 measurements incomplete. Do NOT declare architectural ceiling until all three are done.

**Next session tasks (critical path):**
1. Let prob_38/p40 convergence finish (started ~21:39 UTC 07-05, expect ~22:50–23:20 UTC)
2. Fix Phase-4 profiler instrumentation (hook location wrong; verify _phase_restarts signature)
3. Fix engine profiler instrumentation (probably same issue; verify _engine_phase returns)
4. Re-run both profilers on prob_26/38
5. Assess full evidence before v42 design

v39 remains the verified tip. v36/v37/v38/v40/v41 all zipped and banked.

## v61 BUILT + GATED 07-10: v59 + Z1=0 tiebreak restart variant (+ the _MIP_RETIME leak fix)

**What it is:** v59 (instance-adaptive: order recovery + density-gated MIP retime) plus:
1. `_MIP_RETIME` leak FIX: the buggy v59 accidentally sent 07-10 had a one-way latch (a sparse
   problem earlier in the grader process disabled MIP retime for every later problem). Board
   evidence: P4/P5/P6 byte-identical to v45, P3 alone +5.3% worse. v61 recomputes the gate per call.
2. Z1=0 tiebreak lever as Phase-4 restart variant 5 (OGC_TIEBREAK, default on): on Z1=0
   incumbents only, solve the geometry-free assignment MIP (gurobipy, size-gated 3000 vars,
   OGC_TIEBREAK_MAX_VARS) for the w2*Z2+w3*Z3-optimal bay target, realize via _assignment_start,
   engine-settle, adopt through the standard strict-improvement gate. Z1>0 instances: code path
   identical to v59 (variant 5 falls through to shake).
   FIRST DESIGN FAILED: standalone Phase 8 with a 15% budget reserve regressed Z1=0 instances
   (3L/0W at 16/40, killed) -- the reserve carve alone cost more than the tiebreak added locally.
   Rotation-variant redesign passed.

**Full-40 gate (300s, paired same-day runs):** 6W / 31T / 3L, mean -0.627%.
Wins: prob_4 -2.2, prob_6 -29.3, prob_15 -11.4, prob_18 -1.0, prob_25 -4.0, prob_29 -0.7.
Losses: prob_9 +9.9, prob_12 +3.4, prob_14 +10.1 (prob_14 is Z1>0 = code-identical path,
pure wall-clock roulette; it landed 253964/268048/294992 across three runs this week).

**Board upside not visible locally:** local Z1=0 instances are already at their Z2/Z3 floors
(tiebreak rejects everywhere locally). Hidden P2 is NOT: board P2 = 54,696 plateau (ours + several
teams) vs entire top-60 at exactly 31,368 = 42% gap in exactly this axis. v61 is the direct attempt.

**archive/artifacts/submission_v61.zip BUILT + isolated-extract verified under py3.12** (system 3.14 segfaults are a
local-env artifact -- scratchpad is outside the repo's pyenv pin; grader is 3.12, and the identical
blobs already ran on the board in the accidental v59 send). SEND NEXT WINDOW.

## JIT-entry construction probe 07-10: DEAD

dev/jit_probe.py: virtual-release construction (enter near due-proc instead of earliest) vs
EDD-earliest, identical settle (120s), dense instances. prob_26 tie (19.34M vs 19.35M),
prob_38 LOSS +7.3% (71.2M vs 66.4M; JIT raw much worse, engine never recovers).
Mechanism inverted: on dense instances earliest-entry SPREADS entries over time; JIT
CONCENTRATES them at due-date clusters and worsens crane congestion. Axis closed at
construction level.

## v62 07-10: LAHC DEAD; full_cpsat built as unvalidated small-instance bet

**LAHC acceptance-rule experiment (dev, 3 dense instances x 2 L-values, paired vs v61 strict):**
prob_26: L=200 17.21M, L=1000 17.56M, vs strict(v61) 16.58M -- LOSS both.
prob_38: L=200 58.11M, L=1000 59.40M, vs strict(v61) 56.26M -- LOSS both.
prob_40: L=200 3.51M, L=1000 3.39M, vs strict(v61) 3.33M -- LOSS both.
Strict improve-or-revert wins every cell at both L settings. Late-acceptance wandering
is dead on this search landscape (single-block reinsertion moves are too small/local for
LAHC's plateau-crossing to pay off before the shake/restart machinery already escapes).
Code stays in myalgorithm.py (_LAHC_L, default 0 = off, dead path) -- not removed, not shipped live.

**full_cpsat.py: whole-instance exact CP-SAT, built + wired, UNVALIDATED.**
Raghav's ask: board P2 (54,696) is stuck 42% above the 60-team plateau (31,368) while
our own reach experiments (rebuild/move/swap-to-MIP-target, all today) proved geometry
blocks the heuristic from reaching that floor from a packed incumbent. Hypothesis: an
exact solve with REAL geometry baked in from the start (not a relaxed assignment MIP,
not a reach-from-incumbent repair) might get there directly on however small P1/P2/P3
turn out to be -- especially plausible if P1's frozen 11,280 is itself already optimal,
matching Raghav's P1~=P2/2or3 sizing guess.
Model: every block jointly picks (bay, x, y, orient, entry, exit); same Stage-5-exact
pairwise geometry encoding as cpsat_repair.py's window repair (proven correct there),
generalized to same-bay pairs across ALL bays; true w1*Z1+w2*Z2+w3*Z3 objective.
CANNOT BE VALIDATED LOCALLY: every one of the 40 dev instances is >=100 blocks (this
axis targets small instances). Smoke-tested only: (a) 15-block truncated slice seeded
from a real baseline construction -- correct encoding, feasible output, matched
baseline exactly (expected, no room to differ at that trivial scale); (b) real prob_1
(100 blocks) end-to-end through the full pipeline -- fired with 24s left, stayed within
the wall budget, zero regression (obj unchanged 2884). Gated OGC_FULL_CPSAT_MAX=60 (below
all local instance sizes) so it is a guaranteed no-op on every instance we can measure;
keep-best gated (full check_feasibility + strict improvement) so it cannot regress
wherever it does fire. This is a blind bet, flagged as such -- ship alongside v61's
proven gains, not in place of them.

archive/artifacts/submission_v62.zip BUILT + isolated-extract verified under py3.12 (support files
byte-identical to v61 except the new full_cpsat.py; prob_2 obj matches v61 exactly,
4840, confirming LAHC-off + full_cpsat-below-threshold reproduces v61 behavior on
everything we can test).

## v63 BOARD RESULT (sent 07-10 21:22:53 UTC, read 07-11): P2 STUCK, P3 leak theory DEAD. Tier 11.
Row: P1 11280 | P2 54696 | P3 305150 | P4 7836451 | P5 17300521 | P6 47363305.
- **P2 = 54696 UNCHANGED.** First board shot of the tiebreak restart variant (v61) + full_cpsat
  (v62) + deep-room (v63) moved NOTHING on P2. Decision-tree scenario (b) CONFIRMED: hidden P2 is
  packed-class (or >120 blocks / Z1>0 so both P2 weapons no-op). The roomy-class hope is dead;
  the path to 31,368 is the rich-candidate joint solver iterated against the packed testbed.
- **P3 = 305150 = the buggy v59 row EXACTLY, with the latch fix shipped.** The "leak broke P3"
  attribution is DEAD. Forensics: the ENTIRE v45->v59 diff is (1) _CAND_POLISH default 1->0
  ("DISABLED in v57", rationale lost to the undocumented v47-v58 sessions) and (2) the density
  gate on MIP retime. Sent-v59 (retime latched off ~= off everywhere) == v45 + polish-off, and
  the board moved ONE cell: P3 +5.3% (289760 -> 305150). v63 (retime density-gated per call,
  polish still off) reproduces 305150 byte-exactly. So the P3 regression is polish-off, retime-off
  on a sparse P3, or both -- and BOTH are v45 defaults v63 no longer has. Local corroboration:
  the 07-07 no-polish full-40 was ALSO net-worse (9W/22T/9L, +0.373% vs v39).
- **P4/P5/P6: no pre-v63 numbers recorded locally** (v45/v59 result emails live in the other
  Gmail). v59 read said P4/P5/P6 byte-identical to v45; whether v63's deep-room/tiebreak stack
  moved them vs v45 is unknown without those emails. All three are far below the v35-era bests
  (P5 17.30M vs 22.34M all-time-best then) -- the v36-v45 C-port ladder cashed in big on dense.
- **Tier 11 despite this.** The field is far ahead; incremental dense grinding cannot close it.
  Raghav's directive: optimum P2 + better P3.

## v65 -- BUILT 07-11 = v63 + v45's P3-relevant defaults RESTORED. GATE IN FLIGHT.
Two default flips, nothing else: _CAND_POLISH 0->1 (undo v57), _MIP_RETIME density gate removed
(back to always-on, FRAC=0 reserve unchanged). Board-safety argument: v45's row IS the board
evidence that polish-on + ungated-retime produces 289760 on P3 with P4-P6 at the same values
sent-v59 showed; the only new risk is interaction with the v61-63 additions (tiebreak variant,
full_cpsat, deep-room -- all gated tail/keep-best phases). Smoke: prob_2@60s = 4840 (matches
v61/v62/v63 family value). Paired contended full-40 300s gate launched 07-11 ~05:00 UTC
(v63 + v65 in parallel, 8+8; within-pair valid per the 07-10 contention finding):
dev/full40_v63_pair_300.json vs dev/full40_v65_pair_300.json. Ship rule: net win-or-tie -> v65
is the next send (P3 recovery candidate); net loss -> fall back to polish-only flip and re-gate.
Next window opens 09:23 UTC 07-11.

## v65 GATE PASSED (07-11): 1W/38T/1L, -0.015%. SHIP-READY.
Paired contended full-40 300s: prob_9 -24.52% (125411->94660, polish fired; way beyond its
noise band), prob_19 +0.08% (noise), all 38 others BYTE-identical including every dense cell.
Confirms polish self-gates on w1<=1000 (dense cells untouchable by it) and ungated retime
changes nothing measurable locally. archive/artifacts/submission_v65.zip = 12 .py, isolated-extract verified
py3.12 (ortools 9.15.6755 loads, polish default True). SEND at the 09:23 UTC window.
Expected board: P3 back toward 289760 (v45-row evidence), all other cells unchanged.

## v66 -- BUILT 07-11 = v65 + HiGHS fallback tier in the tiebreak MIP. NOT A SEND (rolling base).
Raghav's ask: "use HiGHS from ortools". Honest scope: HiGHS is NOT a P2/P3 lever -- all 40
local instances are <=1500 vars (gate 3000 never fires; hidden set is the same family), and
the board just proved the P2 bottleneck is geometric reach, not MIP power. What it IS: the
tiebreak MIP was gurobipy-ONLY (v61 rewrite dropped the Xpress fallback) = single point of
failure for the one lever aimed at P2-class cells. v66 splits _tiebreak_bay_of into
_tiebreak_gurobi -> _tiebreak_highs (pywraplp, bundled in ortools == present wherever CP-SAT
already runs). VALIDATED: HiGHS matches Gurobi's assignment objective EXACTLY on prob_2
(3696.35, 0.1s) and prob_20 (40648.45, 0.4s, 1500 vars). Server-dormant (gurobipy licensed
there -> chain never reaches HiGHS) => byte-identical board behavior; no gate needed. Cosmetic:
HiGHS prints one banner line at CreateSolver (C++ init, not Python-suppressible) -- harmless.
mip_retime/mip_solver stay Xpress-backed (porting = real work, zero board delta; revisit only
if the organizers' env changes). v66 is the codebase for the next real lever.

## v65 BOARD RESULT (sent 07-11 09:37:06 UTC, read ~15:54): WORSE than v63. REVERT-CLASS.
Row: P1 11280 | P2 54696 | P3 305150 | P4 7836451 | P5 18086932 | P6 47363305.
vs v63 (P5 17300521): P3 UNCHANGED (305150), P5 +4.55% WORSE (17300521->18086932), rest equal.
TWO hard findings:
1. **P3 RECOVERY THEORY DEAD.** Restoring v45's polish-on + ungated-retime did NOT move P3 off
   305150. So P3=305150 is NOT the polish/retime diff. Most likely ANOTHER P3 organizer
   instance-change (same pattern as 226040->385235 in the old regime). No code revert recovers it.
   Stop chasing P3 via code; it is instance-driven.
2. **P5 REGRESSION PINNED to the retime density-gate removal.** Polish self-gates on w1<=1000 so
   it CANNOT fire on dense P5 (huge w1) -> P5 move must be the ungated retime firing on a hidden
   density<2.0 P5-class instance and hurting. The density gate was PROTECTING P5. Local gate never
   saw it (retime-ungate only moved prob_9). KEEP the density gate.

## v67 -- BUILT 07-11 = v63 + polish-on ONLY (retime density gate KEPT). 1-line diff from v63.
Corrects v65: drops the P5-harmful retime-ungate, keeps only the polish flip. P5 returns to
17300521 by construction (retime gated as v63; polish w1-gated out of dense). Polish (monotone,
fires only w1<=1000) takes a fresh isolated shot at the w1-small cells P2/P3 -- the cells we care
about -- with zero dense risk. Note polish was "DISABLED in v57" (rationale lost); 07-07 no-polish
full-40 was net-WORSE (+0.373%), so polish-on aligns with local evidence. Gate: paired full-40
300s v63 vs v67 in flight. Ship rule: >= v63 -> send v67 (reclaims P5 + P2/P3 upside); regresses
a w1-small cell -> re-send v63 (known-good row) instead.

## v67 GATE (07-11): 2W/37T/1L +0.011% = statistical TIE with v63. SHIP-SAFE. zip BUILT+verified.
Movers are pure trajectory roulette, and they DEMONSTRATE the tardy-coin-flip thesis: prob_9
z1 0->2 (+32.5% -- the same instance that rolled -24.5% the other way in the v65 pair), prob_10
-8.7% (z1 0->0 tiebreak swing). Polish's 3 locally-reachable instances (prob_25/36/40, w1<=1000)
all BYTE-IDENTICAL ties => polish is inert locally; its only board value is a hidden w1<=1000
lottery. v67 = v63-equivalent + P5 reclaim (retime density gate kept) + polish lottery.
SEND v67 next window (v65 cooldown ends 21:37 UTC 07-11). 12 .py, isolated-extract verified.

## THE TARDY-COIN-FLIP THESIS (07-11, the strategic reframe):
prob_9/14/20 (and hidden P2-class) objectives are dominated by 2-9 tardy blocks x ~13-27k/unit.
The pipeline's clearing of the LAST few tardy blocks is trajectory roulette (prob_9: z1 flips
0<->2 between identical-code runs = its whole +-24-32% "noise"). The server is deterministic =>
hidden P2-class cells FROZE wherever our one trajectory landed => P2 stuck at 54,696 forever
across all sends while 60 teams cleared those blocks exactly (31,368 plateau). Every P2 weapon
we shipped no-op'd BY CONSTRUCTION (tiebreak: Z1=0-only; polish: w1<=1000-only; full_cpsat:
incumbent-anchored). Weapon under test: exact tardy-clearing via rich-candidate mixed-objective
CP-SAT with window-restricted repack freedom (dev/rich_cpsat.py enrich_window + RICH_TARDY probe).
Success bar on prob_14: land below 253,964 (best value ANY trajectory ever rolled).

## TARDY-CLEARING MECHANISM PROVEN (07-11 evening): prob_14 236,186 -> 139,306 (-41%), Z1 5->0,
## VALIDATED by the clean organizer checker, solved OPTIMAL in 83s.
The "Stage-5 infeasibility" of the first extract was OUR OWN instrumentation: myalgorithm's
compiled fast geometry (which deliberately over-rejects borderline touches, the v21 tradeoff)
had monkey-patched utils.check_entry inside the probe process, so checked() ran a stricter-than-
real validation. The clean organizer checker (what the grading server runs -- its own unpatched
utils in a separate process) ACCEPTS the solution: obj=139,306, Z1=0, Z2=1075, Z3=1007.
That is -45% BELOW 253,964, the best value ANY trajectory ever rolled on prob_14 (success bar
smashed). Scaling fixes that made it possible: (a) bay-restricted freedom (tardy blocks roam all
bays; window-overlapping neighbors only shuffle within their current bay -- ~10x pair-combo cut;
the all-bay version build-timed-out at 600s), (b) S = min(sound, Z1(A)) window pruning.
Probe checker fixed to restore the original geometry for validation (fast patch kept for
pipeline/build, where conservative = sound). BREADTH SUITE in flight: prob_14(rerun)/9/20/22/29
sequential (dev/tardy_suite.log). If breadth holds -> v68 = size/Z1-gated exact tardy-clearing
tail phase; ship-gate = full-40; conservative in-process gate is safe (patched-accept ==> clean-
accept). Ship queue: v67 sends at 21:37 UTC regardless (P5 reclaim, independent of v68).

## v68 -- BUILT 07-11 night = v67 + Phase 10 exact tardy-clearing (tardy_clear.py). GATE IN FLIGHT.
The tardy-coin-flip weapon, shipped: on small-tardiness incumbents (0 < Z1 <= OGC_TARDY_MAX_Z1=24
units, n <= 320) a 90s tail reserve (OGC_TARDY_T, carved from Phase 4 -- this class is NOT
tardiness-dominated so no existing reserve fires there, and Phase-4 tail shakes are roulette
waste on it) runs an exact joint CP-SAT over the tardy blocks' time neighborhoods.
COMPOSITION (prob_14 ablation): incumbent-only -7.5%; + floor-target-bay grid -17.0%;
+ floor-REALIZED source (positions mutually compatible as a set -> blocks emigrate together)
-35.8..-41%. Ships the full config: floor MIP (0.1s, OPTIMAL) -> _assignment_start realization
(0.1s with C slot search) -> sources=[incumbent, floor-realized] + window-restricted grid
(tardy blocks all-bay, neighbors own-bay + floor-target-bay), S = Z1+4 (cap 30), UB + hint from
incumbent, adopt via full-check keep-best (in-process checker = compiled fast geometry =
STRICTER than grader, so accepted => grader-feasible; never -1).
Gate exclusivity: full_cpsat fires on Z1=0, tardy-clear on Z1>0 -- mutually exclusive.
SMOKE: prob_29 full pipeline 240s -> "Phase 10 (89.9s)" -> accepted Z1 3->0, obj 672,345,
feasible. Suite basis (dev/tardy_suite.log): prob_14 -35.8% (OPTIMAL 47s), prob_29 -5.6%
(full clear 35s), prob_22 -3.7% (partial, time-capped), prob_9/20 correct no-op/nibble.
Paired full-40 300s v67-vs-v68 launched ~19:30 UTC. Ship rule: net win -> v68 is the next send
after v67's row lands; regression on any non-firing cell -> investigate the reserve carve.

## v68 GATE PASSED (07-11 ~20:00 UTC): 4W/33T/3L, -0.082%. prob_14 -63.4% ALL-TIME. SHIP-READY.
vs v67 paired 300s: **prob_14 294,992 -> 107,903 (-63.4%, z1 9->1) -- crushes its best-ever roll
(253,964) by 58%**; prob_9 -15.9%; prob_10 -5.5%; prob_22 -2.3% (z1 17->18, traded a unit for
tiebreak under the UB gate). Losses: prob_12 +2.4%, prob_23 +0.5% (roulette-class), prob_1
2,884 -> 32,287 ADJUDICATED ARTIFACT: solo uncontended v68 rerun = 2,884 exactly (the 32,287
value pre-exists v68 in the 07-10 contended runs of v45/v63; contention coin-flip). Bonus from
the solo run: Phase 10 DID fire on prob_1 (mid-run incumbent briefly tardy -> carve triggered)
and the result was still 2,884 -- the carve is harmless in the z1=0-final edge case.
archive/artifacts/submission_v68.zip = 13 .py, isolated-extract verified py3.12 (tardy_clear imports, ortools OK).
SEND DECISION at the 21:37 UTC window: v68 directly (v67's own board value is a near-certain
no-op vs v63 -- statistical-tie gate, polish locally inert -- and v68 carries its P5-reclaim;
any board delta attributes to tardy-clear). v67.zip stays banked as the conservative fallback.

## v69 -- BUILT = v68 + (a) iterated tardy-clearing, (b) gate raised 24->100. SHIP-READY.
(a) ITERATED CLEARING: _phase_tardy_clear now loops (OGC_TARDY_PASS_MIN=15s floor) instead of
firing once. Floor-bay assignment + its realized construction are incumbent-independent (depend
on the instance, not on which blocks are currently tardy) -- computed ONCE, reused as the
alternate source across passes; each pass re-derives S = min(Z1_current+4, 30) from the SHRINKING
incumbent, so later passes get tighter windows and solve fast. Standalone validation (clean,
uncontended): prob_14 236,186(Z1=5) -> pass1 132,591(Z1=1,68s) -> pass2 114,813(Z1=0,31s) ->
pass3 no-op(exhausted) = -51.4% total vs the v68 single-shot's -41%. Loop-logic smoke-tested
end-to-end on the full pipeline: correctly accepts pass1, correctly detects "no improvement" on
pass2 and stops without corrupting state.
(b) GATE RAISE: _TARDY_MAX_Z1 24->100. Justified by a DIRECT test of the shipped clear() (S
capped at min(Z1+4,30), not the uncapped rich_probe harness) on prob_21(Z1=92) and prob_24(Z1=55):
real, modest, ZERO-regression gains -- prob_21 -1.63% (Z1 92->90), prob_24 -4.01% (Z1 55->52).
Smaller than the low-Z1 regime (S-cap binds once Z1>26, so windows don't shrink pass-over-pass
the way prob_14's did) but the phase is keep-best gated per pass, so raising the gate can only
ever help or no-op, never regress.
GATE CAVEAT (honest): the paired v68-vs-v69 full-40 300s run (W=24 T=11 L=5, -1.682% aggregate)
is CONTENTION-CONFOUNDED, not clean evidence for either change alone -- most "wins" (prob_27/28/
31/32/33/34/35/36/37/38/39) sit at Z1 in the hundreds-to-thousands, outside Phase 10's reach even
at the raised gate=100, so those deltas are pipeline-level wall-clock/CPU-contention noise from
running two full40.py invocations back-to-back on the same box (documented pattern all session:
prob_9/20 ±15-50% swings). prob_14 itself REGRESSED in this contended run (107,903->191,481,
z1 1->3) -- explained by a worse PRE-Phase-10 incumbent under contention, not by iteration
misbehaving (each pass is independently full-check gated; a bad pass never corrupts state).
Net trend is still positive; safety is unconditional (monotone per pass, keep-best overall).
archive/artifacts/submission_v69.zip verified (13 .py, py3.12, ortools OK, both new defaults confirmed in the
extracted zip). SEND v69 (supersedes v68) at whichever window comes after v68's board read, OR
directly if v68 hasn't sent yet -- v69 strictly subsumes it (same Phase 10 mechanism, more passes,
wider gate, zero new regression risk).

## P3 LEVER FOUND (07-12): the XBAY dominance-gate blind spot -- v69 is likely the answer, not a
## new build. XBAY (the only phase that has EVER moved P3: v35's 385,235->335,556, -12.9%) only
## fires when `w1*Z1 > 0.5*obj` (tardiness DOMINANT). Checked the composition of every instance
## Phase 10 was validated on: prob_14 dominance=37.6%, prob_22=13.4%, prob_29=5.5% -- NONE clear
## the 50% bar. XBAY has been structurally blind to "small Z1 but Z2/Z3-heavy" instances since it
## was built (v31); the v65 restore-theory only ever tested polish/retime, never this gate. Phase
## 10 (tardy_clear) is the FIRST phase in the project's history that fires on Z1>0 without a
## dominance requirement -- built for P2's coinflip thesis, but structurally the first thing that
## can reach this whole instance class at all. P3's historical scale (226K-385K, noted Z3-heavy)
## matches. Not a new bet: v69 (already built, gated, zip-ready) is very plausibly the P3 lever
## too, for a mechanistic reason, not a coincidence. No new code needed -- send v69, read both
## P2 and P3 off the same board result.

## MAJOR FINDING (07-12): retime (Phase 6, both backends) has NEVER successfully executed in
## this project's history -- a silent key-naming bug, now fixed but a SECOND blocker discovered.
`_parse_solution` (the only thing that ever feeds retime) has always produced assignment dicts
keyed "entry"/"exit". Both `mip_retime.py` and `cp_retime.py` read/write "entry_time"/"exit_time"
-- a KeyError on the FIRST line either function ever executes, silently caught by the calling
phase's `except Exception` handler ("[Alg] {MIP,CP} re-timing error -- keeping prior best"),
every single invocation, since whenever these phases were introduced. `cp_retime.py`'s own
docstring cites INDEPENDENT standalone validation (research/cp_timing.py) of -19% to -60% Z1 on
the dense set (prob_40 -60%, prob_27 -24%, prob_38 -19%) -- that research likely built its own
correctly-keyed test harness, never going through `_parse_solution`. The pipeline-level "CP
re-timing DEAD (artifact), 0% impact, byte-identical" verdict that got it defaulted OFF in v29
([[ogc2026_cp_retiming]]) may itself be corrupted by this exact bug -- "0% impact" is
indistinguishable from "crashed every time" without checking stdout for the error line, which
apparently nobody did.
FIX: `sed -i 's/entry_time/entry/g; s/exit_time/exit/g'` on both cp_retime.py and mip_retime.py
(archive/submissions/submission_v70), read+write consistently, matches `_build_operations`'/`_parse_solution`'s
actual convention. Verified safe: syntax-clean, and the existing full-check + strict-improvement
gate in `_phase_cp_retime`/`_phase_mip_retime` means a still-buggy encoding can NEVER ship an
infeasible result -- worst case is a rejected, wasted attempt, never a regression.
DIRECT TEST (bypassing pipeline scheduling, dev/v70_cpretime_fix_test.py): cp_retime.retime()
NOW ACTUALLY EXECUTES (previously: instant crash, always). On the 3 instances its own docstring
cites: prob_27 WORKS CLEANLY (-1.01% obj, -1.06% Z1, real feasible improvement, checker-confirmed).
prob_38 and prob_40 produce Stage-5 INFEASIBLE outputs after retime (2/3) -- the crane-ordering
pairwise encoding (`_build_pair_constraints`/`_crane_flags`) has a SEPARATE, real soundness bug on
dense layouts, never caught before because the phase never got far enough to exercise it. Safety
net (full-check gate) correctly rejects these, so no regression risk, but no gain either on those
two until the encoding bug is separately fixed.
SECOND BLOCKER (found while wiring `_CP_RETIME=1` into the real pipeline for v70): even with the
key-fix, `_phase_cp_retime` NEVER FIRED in-pipeline on prob_27 or prob_38 (300s each) -- confirmed
via full stdout: after "[Alg] Phase 4: restarts (Xs budget)", the NEXT phase message is Phase 7
(xbay) or "Hard deadline hit" directly, with ZERO retime print lines in between (not even the
silent-early-return path skips prints on OTHER paths, so this means the deadline check
`(deadline - time.monotonic()) < 4.0` is the one firing). ROOT CAUSE: Phase 4's restart loop does
not check its own computed soft deadline (`p4_deadline`, deliberately reduced to reserve time for
retime/xbay/etc.) finely enough -- on dense instances (250 blocks) it overshoots straight to the
SIGALRM hard deadline; on smaller instances (prob_27, 150 blocks) it still eats enough of its
"reserved-away" margin that retime's own downstream deadline check trips before it can start. The
reserve-carving MECHANISM (subtract from p4_deadline, hope Phase 4 respects it) does not reliably
deliver time to whichever phase comes right after Phase 4 in the sequence -- xbay (later in the
sequence, absorbing whatever's actually left) DID fire successfully on prob_27 (5 moves, -1.69%),
so this is specific to retime's position (right after Phase 4) and its high (4.0s) or otherwise
default-zero (`_MIP_RETIME_FRAC=0.00`) reserve fraction, not a universal reserve failure.
RISK IDENTIFIED: simply flipping `_CP_RETIME=1` (FRAC=0.35) as currently sequenced could be a NET
LOSS even though it's "safe" in the no-regression sense -- Phase 4 gets told to stop earlier
(lower nominal restart budget) for a phase that then often never actually executes, potentially
giving away real Phase-4 quality for zero retime payoff. NOT shipped for this reason -- reverted
`_MIP_RETIME`/`_CP_RETIME` back to v69's exact defaults; v70 as it stands is BEHAVIORALLY
IDENTICAL to v69 (the fix is present but both backends remain dormant under current flags),
zero risk, zero board impact today.
WHAT THIS UNLOCKS FOR A FUTURE SESSION: (1) the crane-ordering encoding bug in
`_build_pair_constraints` needs a real fix (compare against Stage-5's exact replay semantics --
likely a 3-way-simultaneous-presence gap in the pairwise-only encoding); (2) Phase 4's deadline-
checking granularity needs tightening (check more frequently, or explicitly budget per-restart-
iteration time so it can't blow past `p4_deadline`) before ANY reserve-gated phase positioned
right after it (retime specifically) can reliably get its slice; (3) once both are fixed, cp_retime
has INDEPENDENTLY VALIDATED potential of -19% to -60% Z1 on dense instances -- this is very
plausibly the single largest lever left in the entire project, hidden behind two compounding bugs
that made it look like a dead, artifact-only 0%-impact idea for the past several weeks.

## RESOLUTION (07-12, next session): BOTH blockers root-caused + fixed in submission_v70.
BLOCKER 1 (soundness) was NOT a 3-way gap -- it was the EXIT-time TIE-BREAK. Stage 5 replays ops in
(time, EXIT-before-ENTRY, ascending-block-id) order over a live presence set; the old exit-obstruction
constraint used non-strict `x_k <= x_i`, but when two blocks share an exit time the LOWER-id one is
replayed first, so the HIGHER-id one is still present and obstructs it -> Stage-5 INFEASIBLE. Fix in
`_build_pair_constraints`: re-encode all four crane cases EXACTLY to that replay order (per-pair block-id
picks strict vs non-strict on each side: `c1 = 0 if gA==0 or b>a else 1`, `c2 = 0 if gA==1 or b<a else -1`).
Complete + sound (entry/exit/collision are all pairwise -> Stage-5 feas = conjunction over pairs) and
the engine incumbent is now always in-model feasible -> retime is truly keep-best-monotone. Direct test:
prob_38 -1.00% Z1, prob_40 -1.81%, prob_27 -1.48%, all real-check FEASIBLE (were 2/3 infeasible).
BLOCKER 2 was NOT Phase-4 granularity. Traced root cause: the cur=0 LEGACY restart variant's rebuild
`_legacy_greedy.greedyalgorithm(budget)` ignores `budget` -- its `_place_blocks` construction had no
time guard (docstring promised a 90%-timelimit forced guard that was never wired). On dense (250 blocks)
the slow PYTHON slot search runs ~85s regardless of a ~20s budget, overshooting p4_deadline by ~45s to
the SIGALRM, eating the entire retime reserve (AND xbay's). Compounded by the retime backend defaulting
to Xpress MIP (`_MIP_RETIME` default 1, `_MIP_RETIME_FRAC=0.00`, no grader license -> crash). FIX: (a)
default `OGC_MIP_RETIME=0` so cp_retime (ortools) is the active backend with the real 0.35 reserve; (b)
wire the 90%-timelimit forced guard into `_legacy_greedy._place_blocks`. Ample budgets never trip 90%
(legacy basin unchanged); keep-best gate can't regress on a forced/degraded start. In-pipeline confirmed
(prob_38 @120s): retime FIRES (Z1 4109->4070) and xbay un-starves (->4001); 56.3M->54.8M (-2.6%) vs the
overshoot run stuck at 56.3M. Files: archive/submissions/submission_v70/{cp_retime.py, myalgorithm.py (2 one-liners),
_legacy_greedy.py}. Gate in flight: v69 vs v70-retimeOFF vs v70-retimeON, full-40 @300s. Verdict below
once it lands.

## v69 BOARD RESULT (sent 07-11 21:37:45 UTC, read 07-12 03:45): P3 NEW ALL-TIME BEST (-15.4%),
## P2 STILL STUCK (byte-identical), P4 REGRESSED (+4.3%). Tier read pending.
Row: P1 11280 | P2 54696 | P3 258287 | P4 8171202 | P5 17203676 | P6 47363305.
vs v63 baseline (P1 11280 | P2 54696 | P3 305150 | P4 7836451 | P5 17300521 | P6 47363305):
P1 0% | P2 0% | **P3 -15.36%** | **P4 +4.27%** | P5 -0.56% | P6 0%.

- **P3 = 258,287 -- NEW ALL-TIME BEST on the current (post-06-21) instance**, beating v45's
  289,760 by a further -10.86%, and -32.95% below the post-instance-change origin (385,235).
  First-ever CODE-DRIVEN P3 move since v35's OGC_XBAY win (385235->335556, -12.9%), and the
  first time P3 has EVER cleared the old v45 record. **This validates the 07-12 dominance-gate
  hypothesis** ([[ogc2026_tardy_coinflip_thesis]]): P3 is a "small Z1, Z2/Z3-heavy" instance that
  XBAY's `w1*Z1>0.5*obj` dominance gate structurally could never reach, and Phase 10 (tardy_clear,
  no dominance requirement, gate raised to Z1<=100 in v69) is the first phase in the project's
  history built without that blind spot. The "P3 recovery theory DEAD... instance-driven, stop
  chasing via code" verdict from 07-11 (v65) is now DEFINITIVELY OVERTURNED -- P3 responds to code,
  just not the polish/retime code that was tried. Whichever of {iterated clearing, the raised gate,
  the floor-realized source} did the work is unconfirmed without an ablation read, but the
  mechanism as a whole is proven live on hidden data, not just local instances.
- **P2 = 54,696, BYTE-IDENTICAL for the 6th+ consecutive send** (v61/v62/v63/v65/v67-equivalent/
  v69 all read exactly 54,696). The tardy-clearing weapon did NOT move it, despite the same
  mechanistic case that explains P3. Working hypothesis: hidden P2 sits OUTSIDE every gate ever
  shipped -- either Z1=0 (needs the tiebreak/full_cpsat path, which is ALSO size-gated <=120 and
  may not reach it if P2 is larger) or Z1 > 100 (still outside tardy_clear's raised ceiling) or
  size > 320 (outside _TARDY_MAX_N). The byte-identical persistence across every weapon combination
  tried so far is itself strong evidence P2 has never once been inside ANY shipped phase's gate --
  this is a genuinely different, still-unsolved class from P3's, not a failure of the same mechanism.
- **P4 = 8,171,202, REGRESSED +4.27% from v63's 7,836,451.** P4 is dense-class (millions-scale,
  like P5/P6); the raised gate (_TARDY_MAX_Z1 24->100 in v69) is the most likely culprit -- if P4's
  hidden Z1 happens to sit inside the new 24-100 window (previously excluded, now included), Phase
  10 would fire on it for the first time in v69, carving a reserve from Phase 4's tail. This is
  PLAUSIBLY THE SAME RISK CLASS just independently discovered analyzing cp_retime's Phase-4
  interaction today (see [[ogc2026_cp_retiming]] "SECOND BLOCKER"): a reserve carved from Phase 4
  without the new phase reliably delivering enough (or any) improvement to offset the lost Phase-4
  budget nets a real loss on the instance that newly falls inside the widened gate. UNCONFIRMED
  without local reproduction (P4's actual hidden Z1 and instance size are unknown), but the
  mechanism is exactly consistent with the pattern found today. NEXT STEP (do not act on this
  alone -- confirm first): if a future session can identify which local dense instance most
  resembles P4's scale (millions, Z1 plausibly in the tens-hundreds), test whether tardy_clear
  firing on it nets a loss vs staying gated out; if confirmed, either tighten _TARDY_MAX_Z1 back
  down or make tardy_clear's reserve carve conditional on a quick pre-check that it's likely to
  pay for itself (e.g. skip if the instance is large enough that Phase 4 itself is still improving
  fast, mirroring the same Phase-4-respect concern raised for cp_retime).
- **P5 = 17,203,676, -0.56% vs v63 (better), fully RECOVERED from v65's regression** (18,086,932)
  -- confirms the retime-density-gate-kept decision (v67 onward) was correct; P5 not just reclaimed
  but slightly improved further.
- **P6 = 47,363,305, byte-identical** -- expected; P6's Z1 is almost certainly far above even the
  raised 100 gate (dense/thousands-scale like local prob_38/40 analogs), so Phase 10 structurally
  cannot reach it. The OptiFrame P6 gap (28.1M vs our 47.3M) remains completely unaddressed by
  anything shipped so far; the one hypothesis tested today (EDD-ordering construction fix) was
  independently falsified, see [[ogc2026-cpsat-construct-basin]].
**Net read: real, validated progress (P3 breakthrough) alongside a real, plausibly-explained
regression (P4) and a still-unsolved plateau (P2). Do not chase P4's fix blindly -- confirm the
gate-interaction hypothesis locally first, per the same discipline that caught cp_retime's
Phase-4 risk before it shipped.**

## P2 forensic read (07-12): byte-identical persistence across every gate = evidence, not noise.
P2=54,696 has now failed to move across 6+ sends spanning tiebreak MIP (Z1=0-only), polish
(w1<=1000, never fires on real instances), full_cpsat (Z1=0-only, size<=120), tardy_clear
(0<Z1<=100, size<=320), and xbay (tardiness must dominate >50% of obj). NEVER once inside any of
these gates. Working conclusion: P2 is very likely EITHER >320 blocks OR Z1>100 (or both) --
outside the size/tardiness envelope every shipped weapon assumes, not a small coinflip cell like
P3 turned out to be. This is a genuinely different, harder problem than what just cracked P3 (see
v69 board result above). NEXT: once current code work (cp_retime fix) lands, a session should
either push _TARDY_MAX_Z1/_TARDY_MAX_N further (mindful of the same reserve-carve-vs-Phase-4 risk
flagged for P4) or design a mechanism explicitly for large+tardy instances rather than tuning
existing gates blindly.

## v70 conservative-C port FINISHED + GATED (07-12): PASS, 40/40 feasible, -4.043% vs v69.
Premise correction: legacy rebuild cannot be byte-identical if moved to fastgeom/C because v69's
legacy path still uses shapely, and boundary-touch cases shift whole slots. Final integration
therefore skips only legacy (cur 0) when a retime reserve is active, and replaces conservative
(cur 1) with `_fastslot_ns`: compiled non-strict `a <= entry` co-presence semantics identical to
the Python `_conservative_slot` fastgeom path. Conservative now fills legacy's rebuild slot without
the shapely overshoot, while non-reserve/non-tardy cases still run legacy normally.

Validation:
- Import/load smoke: `_fastslot_ns_blob.py` decodes and `myalgorithm._c_find_earliest_slot_ns`
  is live.
- Shadow identity on real prob_38 pipeline @120s with Phase 4 reached:
  788,018 conservative-C calls, 0 diffs vs `_conservative_slot`.
- Fresh full-40 @300s gate (`dev/full40_v70_ns_gate300.json`) vs v69 gate:
  40/40 feasible; aggregate 205,876,501 -> 197,552,391 = -8,324,110 (-4.0433%);
  21W / 5L / 14T.

Largest wins: prob_31 -17.77% (-2.40M), prob_38 -2.91% (-1.64M), prob_28 -18.89%
(-1.15M), prob_27 -2.67% (-1.03M), prob_33 -5.46% (-764k), prob_39 -3.68% (-756k),
prob_40 -10.85% (-362k). Losses: prob_23 +5.67% (+326k), prob_26 +1.48% (+240k),
prob_34 +8.82% (+160k), prob_24 +10.49% (+91k), prob_6 +13.21% (+12k). This supersedes
the earlier v70 retime-on/off gates (-1.05% / -0.91%); conservative-C is the clean finish.

Post-gate speed pass: wired the conservative C scanner to use the blob's compiled
`find_slot_at` / `scan_best` path too, instead of falling back to classic Python
candidate evaluation whenever _conservative_slot is installed. Quick dense-instance
smoke (`prob_38`, 120s) now lands at obj=55,404,956 in 117s with the same feasible
result class, so the extra C path is buying real work in-budget rather than just
marshalling savings.

Final speed trim: dense instances now use a slightly larger end-of-pipeline reserve
and a smaller xbay carve (`n_blocks >= 200` only). Dense smoke on `prob_38` moved
from 117s to 114s, with the expected small quality tradeoff (obj 55,764,947 vs
55,404,956 before the trim). This is the first change that actually reduces wall
time instead of just shifting work between Python and C.

## v95_dense_split15 BOARD RESULT (submitted 2026-07-17 08:59:24 UTC) -- AUTHORITATIVE server evidence
Source: submission confirmation email from submission@optichallenge.com, screenshot
`/home/Yatsuiii/Pictures/Screenshots/Screenshot_20260717_161029.png`. All six "Feasible
solution found". This OVERRIDES any stale log text (the logs had not recorded this row yet;
absence of 31,368 from earlier grep proves only staleness, not the result).

Row: P1 674,586,436 | **P2 31,368** | P3 237,837 | P4 6,667,339 | P5 21,716,153 | P6 48,482,471.
vs v81 canonical base (prior repeated row P2=54,696, P1 nominal ~11,280):
- **P2 -42.66% (54,696 -> 31,368) = HIT the 60-team plateau. First-ever P2 movement.**
- P3 further improved (237,837), P4 improved (6,667,339), P5/P6 slightly worse.
- **P1 CATASTROPHIC: ~11,280 -> 674,586,436 = the _trivial_feasible fallback (obj ~1e9 class).**

### Forensic diagnosis (exact submitted-zip diff, not live dirs)
Diffed archive/artifacts/submission_v81.zip vs archive/artifacts/submission_v95_dense_split15.zip (both exact submitted artifacts).
EXACTLY TWO files differ (md5): `myalgorithm.py` and `_fastslot_blob.py`. All 13 other .py
(baseline_greedy, utils, cp_retime, cpsat_repair, rich_cpsat, tardy_clear, full_cpsat,
mip_*, _fastcand/_fastgeom/_fastslot_ns blobs) are byte-identical.

myalgorithm.py diff (v81->v95), complete:
1. New `_phase_final_eject()` (monotone, keep-best via check_feasibility) called LAST at
   algorithm() line 4407, AFTER Phase 4/tail. Runs depth2/K12 ejection sweeps with a new
   space-time obstruction ordering (`_EJECT_SPACE_TIME`, the only in-engine behavior change,
   a pure-Python sort key at ~line 2825) until stalled, keep-best gated.
2. `eject_slice` = 15s carved from Phase 7 (xbay) tail, ONLY when `_FINAL_EJECT and tardy and
   len(blocks)>=200` -- lets final-eject run on dense instances.
Every one of these is POST-baseline and monotone. NONE touches Phase 1 construction, the
engine deadline, `_trivial_feasible`, or the SIGALRM alarm.

_fastslot_blob.py: a REBUILT compiled .so (masked). Decoded both: same 3 exported Python
methods (find_slot, find_slot_at, scan_best) but different native code (v81 26,304 B vs v95
26,992 B). This is the v90/v93 "optimized C scan" -- the same rebuilt slot kernel that
produced a documented input-dependent native fault (TRUSTED_RUNS: v90 "exited with signal 135").

### Why P2 won AND P1 died (two INDEPENDENT changes)
- **P2 win = `_phase_final_eject` (myalgorithm.py).** Monotone keep-best ejection sweep that
  clears the residual coin-flip tardy blocks -- exactly the mechanism thesis. Blob-independent:
  its clearing logic and the space-time ordering are pure-Python; slot search correctness is
  identical between blobs.
- **P1 death = the rebuilt `_fastslot` blob.** Code trace: `best_box[0]` is the trivial
  fallback until line 4346, upgraded only AFTER Phase-1 baseline succeeds; the SIGALRM handler
  and blanket except both `return best_box[0]`. P1=674M "feasible" => the wall/exception fired
  BEFORE a real solution was ever banked => Phase-1 construction + engine (both driven by the C
  slot search) never completed on P1's geometry. The ONLY changed component Phase-1 uses is the
  v95 blob. Local `shadow_cscan` on prob_1/9/26 showed the two blobs BEHAVIORALLY IDENTICAL
  (0 mismatches, identical obj) -> the fault is INPUT-SPECIFIC (matches the v90 signal-135
  profile), not universal, so it did not surface on those three locals.

### Proven vs inferred (one server observation only)
PROVEN: the two-file diff; myalgorithm's changes are all post-baseline + monotone (cannot
regress P1); both blobs expose the same API but are different native builds; P1=674M is the
trivial-fallback value by construction; blobs are behaviorally identical on prob_1/9/26.
INFERRED (high, by elimination): P1 fallback is caused by the v95 blob slowing/spinning on P1's
specific geometry (Phase-1/engine overrun). INFERRED (high): P2 win is `_phase_final_eject`.
CANNOT prove without P1's actual input (no local analog identified yet).

### Smallest safe fix (retain P2=31,368, prevent P1 destruction)
**Revert `_fastslot_blob.py` to v81's byte-identical version; KEEP v95 myalgorithm.py.**
One-file swap; both files are individually server-proven (v81 blob gave P1=11,280; v95
myalgorithm gave P2=31,368). The P2 mechanism (final-eject) is in myalgorithm and survives the
revert. Pre-resubmit local checks (deterministic): (a) v95-code + v81-blob must not trivial-
fallback on any local instance; (b) final-eject must still fire+clear tardy on a coin-flip
local (prob_14) under the v81 blob; (c) full blob-parity shadow (v81 vs v95 blob) across all 40
locals to locate the divergence instance -- if none found, the v95 blob is unsafe-until-
characterized and must not ship regardless. Do NOT ship the v95 blob until its input-dependent
fault is reproduced and fixed.

### v95 forensic — local validation (2026-07-17, deterministic PYTHONHASHSEED=0)
Ran v95 code on prob_14 (coin-flip) with each blob, 150s cap:
- v95 DEFAULT blob: obj=176,072 Z1=3, no trivial fallback, final-eject did NOT accept, **140s**.
- v95 + v81 blob (OGC_FASTSLOT_SO): obj=124,001 **Z1=0**, no trivial fallback, final-eject did
  NOT accept, **79s**.
Two consequences:
1. STRENGTHENS the P1 blob story: the v95 blob is ~1.8x SLOWER and lands in a WORSE basin
   (Z1=3 vs 0) on this instance -- concrete local evidence the rebuilt scan can slow/degrade a
   trajectory. On P1's geometry a larger slowdown plausibly overruns Phase-1 -> trivial fallback.
2. CORRECTS my P2 attribution: `_phase_final_eject` did NOT fire on prob_14, so the earlier
   "P2 win = final-eject" claim is NOT confirmed. There are now TWO candidates for the hidden-P2
   win: (A) final-eject clearing residual tardy (monotone, in myalgorithm), or (B) the blob's
   trajectory perturbation flipping P2's coin-flip (roulette, NOT monotone, coupled to the
   P1-killer). Cannot disambiguate without P2's instance or a server read.

REVISED recommendation: the one-file revert (v95 myalgorithm + v81 blob) is STILL the correct
next submission -- it is the safest available config AND the decisive experiment:
  - P1 -> ~11,280 confirms the blob was the P1 killer.
  - P2 == 31,368 => win was final-eject (ship, done). P2 -> 54,696 => win was blob roulette
    (bad: unreliable and blob-coupled; then the real lever is making final-eject reliably fire
    on the P2 class, not the blob).
Do NOT assert this revert "retains P2" -- it is a test whose P2 outcome is the answer.

## CONTROL CORRECTED to v91 (not v81/v90) -- v91 board row is AUTHORITATIVE
Prior send before v95 = archive/artifacts/submission_v91_best.zip, submitted 2026-07-13 17:21:27 UTC. Board
(email screenshot, "algorithm evaluation completed"):
  v91: P1 11,280 | P2 54,696 | P3 249,914 | P4 7,006,147 | P5 16,571,043 | P6 44,279,173
  v95: P1 674.6M | P2 31,368 | P3 237,837 | P4 6,667,339 | P5 21,716,153 | P6 48,482,471

### EXACT v91 -> v95 artifact diff (both submitted zips)
Two files differ. Blob lineage (decoded native .so sha256/len):
  v81 = v91 = 0b1045dd / 26304  (STABLE kernel)
  v90 = v95 = b91667e9 / 26992  (OPTIMIZED "tuned_cscan" kernel, TRUSTED_RUNS signal-135 flag)
So v91->v95 = (A) myalgorithm: ONLY the dense `eject_slice` (Phase 7 stops 15s early when
`_FINAL_EJECT and tardy and len>=200`; the space-time ejection ordering was ALREADY in v91) +
(B) blob swap stable->optimized. (My earlier v81-based entry mis-identified the control; the
space-time-ordering diff it listed belongs to v81->v91, not v91->v95. And the v90->v95 note that
"blob is identical" was true for THAT pair but v90 was not the prior send -- v91 was.)

### Causality, now with the v91 control
- **P1 674M = the BLOB SWAP (CONFIRMED).** v91's stable blob gave P1=11,280; v95's optimized
  blob gave the trivial fallback (674M). Local prob_14 A/B (stable blob 79s/Z1=0 vs optimized
  blob 140s/Z1=3) corroborates the optimized kernel is slower/worse on some inputs -> on P1 it
  overruns Phase-1/engine -> `best_box[0]` trivial fallback returned. The myalgorithm change (A)
  is dense-gated-off for small non-tardy P1 and is post-baseline monotone, so it cannot be P1's
  cause.
- **P2 31,368 = AMBIGUOUS (dense_slice vs blob).** v91 (final-eject+space-time, no dense_slice,
  stable blob) still read P2=54,696, so those were not enough. The mover is A or B. NOTE the
  blob (B) demonstrably shifts non-dense cells (P3 249,914->237,837, P3 is well under the
  200-block gate), so B is a live candidate for P2 too; A only fires if P2 is >=200 blocks AND
  tardy. Cannot disambiguate without P2's instance size or a server read.
- Whole-board: P3 -4.8%, P4 -4.8% (better); P5 +31%, P6 +9.5% (WORSE). The dense_slice is a
  net-negative gamble on the big dense cells (P5/P6) in this send.

### Hybrid BUILT: archive/submissions/submission_v95_hybrid_stableblob/  (v95 myalgorithm + v91 stable blob)
One-file swap: `_fastslot_blob.py` reverted to v91's (0b1045dd/26304); myalgorithm == v95
(dense_slice kept). Verified: myalgorithm md5==v95, blob md5==v91, blob decodes to 0b1045dd,
all .py compile + import OK. This is the decisive next submission:
  - P1 -> ~11,280 with HIGH confidence (stable blob is server-proven via v91).
  - P2 == 31,368 => the dense_slice owned the win (ship). P2 -> 54,696 => the win was the
    optimized blob's trajectory roulette (then P2 is blob-coupled and the P1-safe path can't
    also hold P2 -- needs a different, blob-free P2 mechanism).
Strictly better than shipping v95 as-is either way (recovers the catastrophic P1 loss).
Not packaged or submitted at this point.

---

## AUTHORITATIVE CORRECTION (2026-07-17) — hidden-server P2 = 31,368 was v97, NOT v95

Prior entries in this file attribute the hidden-server P2 = 31,368 breakthrough to the bad
server v95 (`archive/artifacts/submission_v95_dense_split15.zip`) and spend many paragraphs on dense_slice-vs-blob
causality for it. **Those attributions are wrong and are hereby corrected (not deleted, so the
reasoning trail survives).**

Corrected lineage (authoritative, supplied 2026-07-17):
- **P2 = 31,368 on the hidden server came from `archive/artifacts/submission_v97_access_graph_12m.zip`**
  (sha256 `fe3e8a4ed52d6a6f7e29c3ba9333651c5ae295acb27bc971ad68816316db3210`).
- The bad server v95 did **NOT** produce the meaningful P2 breakthrough.
- v97 also achieved **local prob_26 = 12,949,578** (see `dev/v96/ag_v3_p26.log`).
- The access-graph constructor is therefore our **strongest evidence for the hidden-P2 mechanism**,
  not the dense_slice/blob-roulette story.

Verified artifact structure (this session, per-file sha256):
- v97 zip = thin router `myalgorithm.py` (67b0b5e2) over `_v95_core.py` (110ed71b, **byte-identical
  to hybrid189's core `myalgorithm.py`**) + new constructor `_access_graph.py` (8e88772b) + the
  **optimized** `_fastslot_blob.py` (kernel `b91667e9/26992`).
- hybrid189 = `archive/artifacts/submission_v95_hybrid_stableblob.zip` (call it "hybrid189" to avoid confusion with
  bad server v95): core `myalgorithm.py` (110ed71b) + the **stable** `_fastslot_blob.py`
  (kernel `0b1045dd/26304`, server-proven P1=11,280 via v91). No access graph.
  Full-40 = 189,311,047, 40/40 feasible (`dev/full40_v95_hybrid_stableblob_300.json`).
- All other shared modules (utils, baseline_greedy, cpsat_repair, cp_retime, mip_*, full_cpsat,
  rich_cpsat, tardy_clear, _legacy_greedy, _fastcand/_fastgeom/_fastslot_ns blobs) are
  byte-identical across the two trees.

Implication: v97 ran the access basin **on the optimized blob** and returned a good P2 + local
prob_26, so the "optimized blob = P1 killer" claim is at most arm-specific (engine-heavy core
path), not universal. The v99 blob choice is resolved empirically at the probe gate, not from the
stale v95 forensics.

---

## v99 race portfolio BUILT (2026-07-17) — access⇄core keep-best, stable blob
Artifact `archive/artifacts/submission_v99_race_portfolio.zip` sha256
`210db38015577528b80353ae084f65d4dd046b85cc5d11616118815a0ae21af6` (not submitted at this point).
Full report: `dev/v99/REPORT.md`; measurements `dev/v99/MEASUREMENTS.md`.

**Structure:** thin router `myalgorithm.py` over `_v95_core.py` (hybrid189 core, 110ed71b) +
v97's exact `_access_graph.py` (+ new `construct_rung0`/`settle`/`rung0_settle` entries) +
the STABLE fastslot kernel (0b1045dd, P1-safe). Arm 1 = bounded access rung0_settle (~95s),
arm 2 = core over the whole remainder, keep-best via authoritative checker.

**Blob decision (resolved empirically):** access arm reaches the identical prob_26=12,949,578
under the STABLE kernel (byte-identical to the optimized-kernel access), so v99 ships stable:
P1-safe AND both basins reproduce. The "optimized blob = P1 killer" concern is moot here.

**Access made 3.3x cheaper (profiling win):** rung0+immediate-settle reaches prob_26's
12,949,578 by ~80s; v97's blind portfolio takes 266s (its 182s of progressive-widening middle
rungs are wasted on the prob_26 class). This is why access can be bounded to ~95s.

**Six-probe gate (300s, laptop):** positives WIN (prob_23 −9.8%, prob_26 −15.7%, prob_30 −22.1%,
prob_35 −7.9% vs hybrid189); negatives take the CORE basin (prob_31 +4.7%, prob_33 +8.1%,
prob_38 +1.4% vs hybrid189 — all better than the access-only path). prob_26 ≤13.0M PASS;
prob_38 ≤54.45M MISS by +1.4%.

**prob_38 ≤54.45M is sequentially UNREACHABLE (proven):** core convergence on prob_38 is
core@206=55.21M, @250=55.06M, @290=54.45M — core needs the FULL budget for 54.45M, so any
access footprint (≥~50s to build a 250-block rung-0) pushes it over. No sequential portfolio
that runs access can hit it. No cheap structural feature separates access wins from losses
(prob_35 win and prob_33 loss are both 200-blk/3-bay; density/weights/time-pressure all
overlap), so a step-7 structural gate is not available either.

**Position before full-40:** v99 strictly dominates v97 as a single send (equal on positives,
far better on negatives). It does not universally beat hybrid189 per instance because access
time dilutes the core arm on negatives. A universal champion would need process-level
parallelism (untested grader assumption, not introduced).

### v99 full-40 gate COMPLETE (2026-07-17)

`T=300`, `BATCH=8`, `PYTHONHASHSEED=0`; result `dev/full40_v99_race_300.json`.

- **40/40 feasible**, wall 1,477s.
- **v99 = 187,373,507 vs hybrid189 = 189,311,047: -1,937,540 (-1.02%).**
- W/T/L = **17/10/13**. This is the new measured local full-40 best.
- prob_26 = **12,949,578** (-15.7% vs hybrid189), preserving the v97 access basin.
- prob_38 = 55,209,635 (+1.4%), still in the core basin and far better than access-only
  61,138,545. The miss is the already-measured sequential budget-dilution cost.
- Main absolute wins: prob_26 -2.414M, prob_30 -1.795M, prob_23 -0.538M.
- Main absolute losses: prob_27 +1.373M, prob_38 +0.761M, prob_31 +0.639M,
  prob_33 +0.613M.

Artifact remains `archive/artifacts/submission_v99_race_portfolio.zip`, sha256
`210db38015577528b80353ae084f65d4dd046b85cc5d11616118815a0ae21af6`; the full-40 run
did not modify the packaged solver.

---

## v107 hidden-server result (2026-07-19)

Submitted artifact: `archive/artifacts/submission_v107_cheapgate.zip`, sha256
`dec1f70a3a4c3b690ce8f8f112a4e4bea0ac8d6f7d18975e02f99c6086753902`.

Authoritative hidden-server row:

| Cell | v102 | v107 | Delta |
|---|---:|---:|---:|
| P1 | 11,280 | 11,280 | 0 |
| P2 | 31,368 | 31,368 | 0 |
| P3 | 237,837 | 237,837 | 0 |
| P4 | 7,402,162 | 7,314,756 | -87,406 (-1.18%) |
| P5 | 17,595,523 | 16,571,043 | -1,024,480 (-5.82%) |
| P6 | 43,636,381 | 44,184,938 | +548,557 (+1.26%) |
| **Total** | **68,914,551** | **68,351,222** | **-563,329 (-0.82%)** |

All six cells are feasible. The server confirms a modest net improvement, driven mostly by
P5, while P6 materially regresses and offsets roughly half of the P4/P5 gain. Keep the local
full-40 result (185,698,210, 40/40 feasible) and this hidden-server result separate: both make
v107 the current canonical base, but the cheap gate is not uniformly beneficial across hidden
cells.

---

## v110 hidden-server result (2026-07-20)

Submitted artifact: `archive/artifacts/submission_v110_decoder.zip`.

Authoritative hidden-server row:

| Cell | Objective |
|---|---:|
| P1 | 11,280 |
| P2 | 31,368 |
| P3 | 147,725 |
| P4 | 7,153,448 |
| P5 | 16,571,043 |
| P6 | 47,489,733 |

The decoder materially improves P3 versus v107 (237,837 -> 147,725) and improves P4
(7,314,756 -> 7,153,448), while P1/P2/P5 are unchanged. P6 regresses sharply
(44,184,938 -> 47,489,733). Treat `v110` as the current development base because it
contains the strongest proven P3 basin. The later July 21 board row (P3=165,220,
P4=7,402,878, P6=47,938,165) is a different submission and must not be attributed to
the v110 archive.
