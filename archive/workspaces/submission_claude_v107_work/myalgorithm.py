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
import _v95_core as core
from utils import check_feasibility

try:
    import cp_retime
except Exception:  # noqa: BLE001 -- optional module, absence degrades to no-op
    cp_retime = None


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
    arm regardless of the probe ratio.

    The upper size cap (default 200) restricts the gate to the class where the
    freed budget measurably HELPS the core. On the 250-block dense class the
    effect is inverted: skipping the arm there made the core's trajectory
    WORSE despite +65-88s of budget (local prob_38 +667k vs v102 with only
    +-60k run jitter; hidden-server P6 +548,557 -- the server is deterministic,
    so that regression is systematic). The 150-200 class is where the wins
    live (local prob_27 -2.03M; hidden P5 -1,024,480). Non-monotone budget
    response on the largest instances is a known project finding; the gate
    now stays inside its evidence."""
    if not (os.environ.get("OGC_RACE_CHEAP_GATE", "1") == "1"
            and baseline_obj is not None
            and len(prob_info.get("blocks", ())) >= 150
            and len(prob_info.get("blocks", ()))
                <= int(os.environ.get("OGC_RACE_CHEAP_MAXN", "200"))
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
    """The v102 access arm (bounded rung-0 + ratio-gated settle under a SIGALRM
    backstop, keep-best gated), plus a ported core Phase 6: fixed-layout CP
    re-timing of the settled result in the arm window's natural leftover.

    Core winners always received Phase-6 re-timing inside `core.algorithm`;
    access winners never did -- their settlement loop exits on stall ~7-9s
    before the arm deadline, and measured re-timing of those settled solutions
    is -0.4% in under a second (prob_26 -53,332, prob_30 -26,666). The settled
    solution is banked via keep-best BEFORE re-timing starts, so a CP-SAT
    overrun caught by the arm's alarm can only lose the re-time candidate,
    never the settlement."""
    arm_start = time.monotonic()
    armed, old = _arm(access_budget)
    try:
        settled_rc = None
        if baseline_obj is None:
            a_sol, settled_rc = access.rung0_settle(prob_info, access_budget - 1.0)
        else:
            arm_budget = access_budget - 1.0
            arm_deadline = time.monotonic() + arm_budget
            settle_reserve = min(arm_budget * 0.4, 38.0)
            construct_budget = max(
                1.0, arm_deadline - settle_reserve - time.monotonic() - 2.0)
            a_sol, _rc = access.construct_rung0(prob_info, construct_budget)
            ratio = _rc["objective"] / baseline_obj
            if ratio < core_skip_ratio:
                a_sol, settled_rc = access.settle(prob_info, a_sol,
                                                  arm_deadline - 1.0)
            else:
                print(f"[Race] obvious core basin: rung0/baseline={ratio:.3f}; "
                      "skipping access settlement.")
        best, best_obj = _keep(prob_info, best, best_obj, a_sol)
        if settled_rc is not None:
            best, best_obj = _retime_access(
                prob_info, best, best_obj, a_sol, settled_rc,
                arm_start + access_budget - 2.0)
    except _Deadline:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] access arm failed: {exc}")
    finally:
        _disarm(armed, old)
    return best, best_obj


def _retime_access(prob_info: dict, best, best_obj, a_sol, a_rc,
                   deadline: float):
    """Ported core Phase 6 for the access arm's settled result: per-bay global
    entry re-timing over the FIXED settled layout (pure Z1 reducer), keep-best
    gated by the authoritative checker. Runs only in the arm window's natural
    leftover (>= 6s) on tardy settled solutions; honors OGC_CP_RETIME=0."""
    if (cp_retime is None or not core._CP_RETIME
            or not a_rc.get("feasible") or a_rc.get("obj1", 0) <= 0
            or os.environ.get("OGC_ACCESS_RETIME", "1") != "1"
            or deadline - time.monotonic() < 6.0):
        return best, best_obj
    try:
        assignments, _, _, _ = core._parse_solution(prob_info, a_sol)
        n = cp_retime.retime(prob_info, assignments, deadline - 1.0,
                             per_bay_t=core._CP_RETIME_T)
        if n > 0:
            cand = {"operations": core._build_operations(assignments)}
            before = best_obj
            best, best_obj = _keep(prob_info, best, best_obj, cand)
            if best_obj is not None and before is not None and best_obj < before:
                print(f"[Race] access re-time accepted: {n} bay(s), "
                      f"obj={best_obj:,.0f}")
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] access re-time failed: {exc}")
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
    if not _obvious_core_basin(prob_info, baseline_obj, baseline_z1_frac):
        best, best_obj = _access_arm(prob_info, best, best_obj, baseline_obj,
                                     access_budget, core_skip_ratio)

    # 3. CORE arm: the entire remaining budget as one clean run (the majority winner needs
    #    depth; fragmenting it hurts the budget-sensitive core-win instances).
    core_budget = deadline - time.monotonic()
    if core_budget > 5.0:
        try:
            c_sol = core.algorithm(prob_info, core_budget, baseline_sol, baseline_cost)
            best, best_obj = _keep(prob_info, best, best_obj, c_sol)
        except Exception as exc:  # noqa: BLE001
            print(f"[Race] core arm failed: {exc}")

    return best
