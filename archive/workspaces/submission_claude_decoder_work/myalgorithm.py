"""Submission entry: an anytime two-basin portfolio over the from-empty access-graph
constructor and the v95 core local-search engine, returning a global keep-best.

The two arms reach genuinely different basins and neither dominates.  The access-graph
constructor wins large on the space-constrained / packing-bound class (prob_26: 12.95M vs
the core's 15.36M; similarly 23/24/30/32/35) while the core engine wins on the
crane/schedule-bound class (prob_38: 54.45M vs the access arm's 59.3M; similarly 31/33).
So v99 runs both and keeps the better checker-feasible result per instance.

Allocation is deliberately asymmetric and measurement-calibrated, not an even split:
  * The access basin is reached by a bounded rung-0 + immediate settle (~80s on prob_26 --
    the v97 portfolio's progressive-widening middle rungs are wasted on this class, costing
    it 186s), so the access arm is handed only that bounded window.
  * The core engine -- which needs depth and is the majority winner -- gets the entire
    remaining budget as ONE clean run; fragmenting it (restarts / reserves) measurably
    hurts the many core-win instances (they are budget-sensitive and path-dependent).

Per-instance re-allocation was considered and rejected: no cheap structural feature
(size, weights, packing density, time-pressure) separates access wins from losses --
prob_35 (access win) and prob_33 (access loss) are both 200-block / 3-bay -- so the only
reliable router is to run both arms and keep-best, which is exactly what this does.  There
are no instance-id gates.  keep-best against the authoritative checker gates every step, so
no arm can regress the result below the trivial feasible incumbent banked up front.
"""

from __future__ import annotations

import os
import signal
import time

import _access_graph as access
import _large_repair
import _v95_core as core
import cp_retime
from _order_decoder import OrderDecoder
from _order_search import search
from utils import check_feasibility


class _Deadline(Exception):
    pass


def _alarm(_signum, _frame) -> None:
    raise _Deadline


def _arm(delay: float):
    """Arm a SIGALRM backstop for the access arm, which relies only on wall-clock
    deadlines.  The core engine arms and restores its own SIGALRM, so ours is always
    disarmed before calling it.  Returns (armed, previous_handler)."""
    try:
        old = signal.signal(signal.SIGALRM, _alarm)
        signal.setitimer(signal.ITIMER_REAL, max(0.1, delay))
        return True, old
    except (ValueError, OSError, AttributeError):
        return False, None


def _disarm(armed: bool, old) -> None:
    if not armed:
        return
    try:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    except Exception:  # noqa: BLE001
        pass


def _check(prob_info: dict, solution: dict):
    """Authoritative check result for a feasible solution, or None."""
    try:
        rc = check_feasibility(prob_info, solution)
    except Exception:  # noqa: BLE001
        return None
    return rc if rc.get("feasible") else None


def _objective(prob_info: dict, solution: dict):
    """Authoritative feasible objective, or None if infeasible / uncheckable."""
    rc = _check(prob_info, solution)
    return rc["objective"] if rc is not None else None


def _keep(prob_info: dict, best, best_obj, candidate):
    """Global keep-best against the authoritative checker."""
    obj = _objective(prob_info, candidate)
    if obj is None:
        return best, best_obj
    if best_obj is None or obj < best_obj:
        return candidate, obj
    return best, best_obj


def _obvious_core_basin(prob_info: dict, baseline_obj, z1_fraction: float) -> bool:
    """Cheap basin gate: a ~1-3s minimal-width construction read of the instance.

    When even the cheapest from-empty construction cannot beat 92% of the greedy
    baseline on a large, high-objective instance, the instance is schedule-bound
    (core basin) with high margin -- measured cheap ratios: core basins 27/37/38/39
    at 0.96-1.09 vs the highest large-instance access win (prob_26) at 0.84.
    Skipping the whole access arm there hands the core a near-full budget, which is
    where those instances' remaining losses vs a clean full-budget core live
    (rung-0 alone costs 47-76s and never wins on this class). The n_blocks and
    baseline-objective guards keep every small or low-objective instance on the
    exact v102 path, where the access arm is cheap and misrouting risk is not
    worth taking. The tardiness-dominance guard restricts the gate to the only
    regime it was validated on: every measured skip target is 81-97% w1*Z1,
    while the one known access win with a high probe ratio (prob_22) is 97%
    preference-dominated -- a preference-bound instance must keep its access
    arm regardless of the probe ratio."""
    if not (os.environ.get("OGC_RACE_CHEAP_GATE", "1") == "1"
            and baseline_obj is not None
            and len(prob_info.get("blocks", ())) >= 150
            and baseline_obj >= 1e6
            and z1_fraction >= 0.5):
        return False
    cheap_skip = float(os.environ.get("OGC_RACE_CHEAP_SKIP", "0.92"))
    armed, old = _arm(15.0)
    try:
        _p_sol, p_rc = access.probe_construct(prob_info, 10.0)
        ratio = p_rc["objective"] / baseline_obj
        if ratio >= cheap_skip:
            print(f"[Race] cheap gate: probe/baseline={ratio:.3f} -> "
                  "core-only, access arm skipped.")
            return True
        print(f"[Race] cheap gate: probe/baseline={ratio:.3f} -> access arm runs.")
    except _Deadline:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] cheap gate failed: {exc}")
    finally:
        _disarm(armed, old)
    return False


def _access_arm(prob_info: dict, best, best_obj, baseline_obj,
                access_budget: float, core_skip_ratio: float):
    """The v102 access arm, verbatim: bounded rung-0 + ratio-gated settle under a
    SIGALRM backstop, keep-best gated. Bounded so the core arm keeps the bulk of
    the budget."""
    armed, old = _arm(access_budget)
    try:
        if baseline_obj is None:
            a_sol, _rc = access.rung0_settle(prob_info, access_budget - 1.0)
        else:
            arm_budget = access_budget - 1.0
            arm_deadline = time.monotonic() + arm_budget
            settle_reserve = min(arm_budget * 0.4, 38.0)
            construct_budget = max(
                1.0, arm_deadline - settle_reserve - time.monotonic() - 2.0)
            a_sol, _rc = access.construct_rung0(prob_info, construct_budget)
            ratio = _rc["objective"] / baseline_obj
            if ratio < core_skip_ratio:
                a_sol, _rc = access.settle(prob_info, a_sol, arm_deadline - 1.0)
            else:
                print(f"[Race] obvious core basin: rung0/baseline={ratio:.3f}; "
                      "skipping access settlement.")
        best, best_obj = _keep(prob_info, best, best_obj, a_sol)
    except _Deadline:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] access arm failed: {exc}")
    finally:
        _disarm(armed, old)
    return best, best_obj


def _decoder_attempt(prob_info: dict, dec: OrderDecoder, attempt_deadline: float,
                     seed: int, baseline_obj, probe_at, abandon_ratio):
    """One full search -> polish -> settle -> retime cycle for a single seed,
    within `attempt_deadline`. Reserves settle time from the attempt's own
    budget BEFORE search runs -- search() has no early-convergence exit, so
    without this reserve it consumes the entire window and settle/retime get
    ~0s (measured: prob_33 dropped from -16% to -3.6% until this reserve was
    added). Returns (sol_or_None, abandoned)."""
    attempt_budget = attempt_deadline - time.monotonic()
    settle_reserve = min(attempt_budget * 0.35, 45.0)
    search_deadline = attempt_deadline - settle_reserve
    s_best, _, abandoned = search(
        prob_info, search_deadline, seed=seed, dec=dec, probe_at=probe_at,
        baseline_obj=baseline_obj, abandon_ratio=abandon_ratio)
    if abandoned:
        return None, True
    s_st, _, _, _, _ = dec.decode(s_best.order)
    sol, _ = dec.check(s_st)
    access._reset_order_state()
    sol, rc = access._polish(prob_info, sol,
                             min(attempt_deadline, time.monotonic() + 15.0))
    sol, rc = access.settle(prob_info, sol, attempt_deadline)
    if rc.get("obj1", 0) > 0 and time.monotonic() < attempt_deadline - 3.0:
        assignments, _, _, _ = core._parse_solution(prob_info, sol)
        n = cp_retime.retime(prob_info, assignments, attempt_deadline - 0.5,
                             per_bay_t=core._CP_RETIME_T)
        if n > 0:
            cand = {"operations": core._build_operations(assignments)}
            crc = check_feasibility(prob_info, cand)
            if crc["feasible"] and crc["objective"] < rc["objective"]:
                sol, rc = cand, crc
    return sol, False


def _decoder_arm(prob_info: dict, best, best_obj, baseline_obj: float | None,
                 deadline: float):
    """Fast-decoder ordering-search third arm: a from-empty constructive
    metaheuristic over block ORDERINGS (never anchored to the access/core
    arms' incumbents), settled by the same monotone tail v107 already uses.

    Safety by construction, not by per-instance tuning:
      * Called ONLY after the access arm has already run its own full,
        untouched budget -- this arm's cost is carved exclusively from what
        would otherwise be the core arm's remaining time. On instances where
        the access arm already owns the shipped result, that result is
        completely unaffected by anything this function does or how long it
        runs, because its budget was already spent before this function was
        even called (a 32s tax tested directly on the access arm's own
        budget on prob_26 caused a construction-deadline collapse, +26%
        worse -- confirming access-arm time must never be touched by a later
        stage).
      * A fixed CORE_FLOOR is always preserved for the core arm afterward,
        so core is never reduced to zero even in the worst case (full
        commit through this arm's own deadline).
      * Activation requires a clear, single-checkpoint observed-progress
        signal (30s decoder raw internal cost vs the cheap greedy baseline,
        threshold 0.75) -- measured to cleanly separate real wins (prob_31/
        33/35/40, ratio 0.34-0.70) from the ambiguous band (prob_26/38/39,
        ratio 0.83-0.98) where the signal cannot reliably tell win from loss.
        Instances in that ambiguous band are deliberately left unintegrated
        here rather than guessed at.
      * A block-count cap (200) and a baseline_obj-scale cap (3.0M) were
        both tried to wall this arm off from the risk case seen on prob_40
        (opportunity-cost loss when the arm commits and the bet doesn't pay
        off). Both were rejected: every threshold tested on either axis also
        excluded real, confirmed wins that sit on the same side as the risk
        case -- block count excludes prob_13-20 (250-300 blk, ~204k combined
        confirmed win); baseline_obj excludes prob_28/31/32/33/35 (6.9M-18.7M,
        all confirmed wins). No clean separator was found on size alone, so
        no size cap is applied; the ABANDON_RATIO probe above is the only
        activation gate.
      * N_SEEDS=1 (single seed): a 2-seed keep-best portfolio was tested
        directly (motivated by large measured seed variance on prob_28,
        settled range 2,828,064-3,921,677 across 3 seeds) but the real
        full-40 gate showed it net neutral-to-negative and it specifically
        made prob_28 WORSE in that draw (+163,748) -- confirmed noisy/
        unreliable rather than a real lever, reverted to single-seed.
    """
    PROBE_S = 30.0
    CORE_FLOOR = 30.0
    ABANDON_RATIO = 0.75
    N_SEEDS = 1

    remaining = deadline - time.monotonic()
    if baseline_obj is None or remaining < PROBE_S + CORE_FLOOR + 5.0:
        return best, best_obj

    commit_deadline = deadline - CORE_FLOOR
    armed, old = _arm(remaining - CORE_FLOOR + 2.0)
    try:
        dec = OrderDecoder(prob_info)
        for seed in range(1, N_SEEDS + 1):
            seeds_left = N_SEEDS - seed + 1
            attempt_deadline = (time.monotonic()
                                + (commit_deadline - time.monotonic()) / seeds_left)
            probe_at = time.monotonic() + PROBE_S if seed == 1 else None
            abandon_ratio = ABANDON_RATIO if seed == 1 else None
            sol, abandoned = _decoder_attempt(
                prob_info, dec, attempt_deadline, seed, baseline_obj,
                probe_at, abandon_ratio)
            if seed == 1 and abandoned:
                return best, best_obj
            if sol is not None:
                best, best_obj = _keep(prob_info, best, best_obj, sol)
    except _Deadline:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Decoder] arm failed: {exc}")
    finally:
        _disarm(armed, old)
    return best, best_obj


def algorithm(prob_info: dict, timelimit: float) -> dict:
    started = time.monotonic()
    deadline = started + timelimit

    # Env-tunable split (defaults calibrated for the 300s budget: access ~95s, core ~200s).
    access_frac = float(os.environ.get("OGC_RACE_ACCESS_FRAC", "0.33"))
    access_cap = float(os.environ.get("OGC_RACE_ACCESS_CAP", "105"))
    access_min = float(os.environ.get("OGC_RACE_ACCESS_MIN", "45"))
    core_skip_ratio = float(os.environ.get("OGC_RACE_CORE_SKIP_RATIO", "0.90"))
    dynamic_router = (os.environ.get("OGC_RACE_DYNAMIC", "1") == "1"
                      and timelimit >= 120.0)
    access_budget = max(access_min, min(access_frac * timelimit, access_cap))
    access_budget = min(access_budget, timelimit - 5.0)

    # 1. Bank a feasible incumbent so we can never return infeasible.
    try:
        best = core._trivial_feasible(prob_info)
    except Exception:  # noqa: BLE001
        best = {"operations": {}}
    best_obj = _objective(prob_info, best)

    # Build the core's normal Phase-1 seed before access and reuse it later. Moving this
    # work earlier does not steal engine time: the core skips the identical rebuild, while
    # the seed gives the router a cheap same-instance reference for obvious core basins.
    baseline_sol = None
    baseline_obj = None
    baseline_cost = None
    baseline_z1_frac = 0.0
    if dynamic_router:
        baseline_started = time.monotonic()
        expected_core_budget = max(5.0, timelimit - access_budget)
        try:
            baseline_sol = core._run_baseline(
                prob_info, 0.60 * expected_core_budget,
                deadline - core._ENTRY_RESERVE, deadline - 2.0)
            baseline_cost = time.monotonic() - baseline_started
            baseline_rc = (_check(prob_info, baseline_sol)
                           if baseline_sol is not None else None)
            if baseline_rc is None:
                baseline_sol = None
            else:
                baseline_obj = baseline_rc["objective"]
                if baseline_obj > 0:
                    baseline_z1_frac = (prob_info["weights"]["w1"]
                                        * baseline_rc.get("obj1", 0.0)
                                        / baseline_obj)
        except Exception as exc:  # noqa: BLE001
            print(f"[Race] baseline probe failed: {exc}")
            baseline_sol = None
            baseline_obj = None
            baseline_cost = None

    core._blk_memo.clear()
    core._base_packs.clear()
    core._order_keys.clear()
    access._reset_order_state()

    # 1.5 + 2. Cheap basin gate, then the ACCESS arm unless the gate routed core-only.
    gated = _obvious_core_basin(prob_info, baseline_obj, baseline_z1_frac)
    if not gated:
        best, best_obj = _access_arm(prob_info, best, best_obj, baseline_obj,
                                     access_budget, core_skip_ratio)

        # 2.5. DECODER arm: only on the same class the access arm already runs on
        # (never the gated core-only class), and only after access's own budget is
        # fully spent -- see _decoder_arm's docstring for why this ordering is a
        # hard safety requirement, not a convenience.
        best, best_obj = _decoder_arm(prob_info, best, best_obj, baseline_obj,
                                      deadline)

    # 3. CORE arm: the entire remaining budget as one clean run (the majority winner needs
    #    depth; fragmenting it hurts the budget-sensitive core-win instances). Gets its FULL
    #    nominal budget -- no reserve carved for phase 4 below, unlike an earlier version
    #    (reverted 2026-07-21, see ogc2026_large_repair_shipped memory) that carved a fixed
    #    reserve unconditionally and cost more on budget-sensitive instances (prob_27/30) than
    #    it won on slack-rich ones (prob_26/38).
    core_budget = deadline - time.monotonic()
    if core_budget > 5.0:
        try:
            c_sol = core.algorithm(prob_info, core_budget, baseline_sol, baseline_cost)
            best, best_obj = _keep(prob_info, best, best_obj, c_sol)
        except Exception as exc:  # noqa: BLE001
            print(f"[Race] core arm failed: {exc}")

    best, best_obj = _repair_arm(prob_info, best, best_obj, deadline)
    return best


def _repair_arm(prob_info: dict, best, best_obj, deadline: float):
    """Phase 4: joint multi-bay CP-SAT re-optimization of the current tardiest
    blocks against whichever arm's result won above. Uses ONLY whatever time
    core's own natural early exit leaves before `deadline` -- never a budget
    carved from core, so it has ZERO opportunity cost by construction (an
    earlier version carved a fixed reserve unconditionally and lost more on
    budget-sensitive instances than it won on slack-rich ones). Strict-
    improvement-only and feasibility-gated (see _large_repair.repair's
    docstring), so it can never regress the result; simply no-ops if core
    used the whole budget and left nothing behind."""
    if time.monotonic() >= deadline - 3.0:
        return best, best_obj
    try:
        r_sol, r_obj, _n = _large_repair.repair(prob_info, best, deadline)
        if r_obj is not None:
            best, best_obj = _keep(prob_info, best, best_obj, r_sol)
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] large-window repair failed: {exc}")
    return best, best_obj
