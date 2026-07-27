"""Submission entry: a concurrent two-basin portfolio over the from-empty access-graph
constructor and the v95 core local-search engine, returning a global keep-best.

The two arms reach genuinely different basins and neither dominates.  The access-graph
constructor wins large on the space-constrained / packing-bound class (prob_26: 12.95M vs
the core's 15.36M; similarly 23/24/30/32/35) while the core engine wins on the
crane/schedule-bound class (prob_38: 54.45M vs the access arm's 59.3M; similarly 31/33).
v101 runs both at full depth in clean forkserver workers and keeps the better
checker-feasible result per instance. The original v99 sequential race remains the
fallback when process creation is unavailable. Forking the already-loaded native geometry
extensions directly is deliberately avoided because those module states are not fork-safe.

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
import multiprocessing
from multiprocessing.connection import wait
import signal
import time

import _access_graph as access
import _v95_core as core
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


def _objective(prob_info: dict, solution: dict):
    """Authoritative feasible objective, or None if infeasible / uncheckable."""
    try:
        rc = check_feasibility(prob_info, solution)
    except Exception:  # noqa: BLE001
        return None
    return rc["objective"] if rc.get("feasible") else None


def _keep(prob_info: dict, best, best_obj, candidate):
    """Global keep-best against the authoritative checker."""
    obj = _objective(prob_info, candidate)
    if obj is None:
        return best, best_obj
    if best_obj is None or obj < best_obj:
        return candidate, obj
    return best, best_obj


def _algorithm_sequential(prob_info: dict, timelimit: float) -> dict:
    """The byte-for-byte v99 race logic, retained as the process-failure fallback."""
    started = time.monotonic()
    deadline = started + timelimit

    # Env-tunable split (defaults calibrated for the 300s budget: access ~95s, core ~200s).
    access_frac = float(os.environ.get("OGC_RACE_ACCESS_FRAC", "0.33"))
    access_cap = float(os.environ.get("OGC_RACE_ACCESS_CAP", "105"))
    access_min = float(os.environ.get("OGC_RACE_ACCESS_MIN", "45"))

    # 1. Bank a feasible incumbent so we can never return infeasible.
    try:
        best = core._trivial_feasible(prob_info)
    except Exception:  # noqa: BLE001
        best = {"operations": {}}
    best_obj = _objective(prob_info, best)

    core._blk_memo.clear()
    core._base_packs.clear()
    access._reset_order_state()

    # 2. ACCESS arm: bounded rung-0 + immediate settle (reaches the access basin), under a
    #    SIGALRM backstop.  Bounded so the core arm keeps the bulk of the budget.
    access_budget = max(access_min, min(access_frac * timelimit, access_cap))
    access_budget = min(access_budget, timelimit - 5.0)
    armed, old = _arm(access_budget)
    try:
        a_sol, _rc = access.rung0_settle(prob_info, access_budget - 1.0)
        best, best_obj = _keep(prob_info, best, best_obj, a_sol)
    except _Deadline:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[Race] access arm failed: {exc}")
    finally:
        _disarm(armed, old)

    # 3. CORE arm: the entire remaining budget as one clean run (the majority winner needs
    #    depth; fragmenting it hurts the budget-sensitive core-win instances).
    core_budget = deadline - time.monotonic()
    if core_budget > 5.0:
        try:
            c_sol = core.algorithm(prob_info, core_budget)
            best, best_obj = _keep(prob_info, best, best_obj, c_sol)
        except Exception as exc:  # noqa: BLE001
            print(f"[Race] core arm failed: {exc}")

    return best


def _core_worker(prob_info: dict, budget: float, sender) -> None:
    try:
        sender.send(core.algorithm(prob_info, budget))
    except BaseException:  # noqa: BLE001 -- parent retains the other arm and fallback
        try:
            sender.send(None)
        except BaseException:  # noqa: BLE001
            pass
    finally:
        sender.close()


def _access_worker(prob_info: dict, budget: float, sender) -> None:
    try:
        core._blk_memo.clear()
        core._base_packs.clear()
        access._reset_order_state()
        solution, result = access.portfolio(prob_info, budget)
        sender.send(solution if result.get("feasible") else None)
    except BaseException:  # noqa: BLE001 -- parent retains the core arm and fallback
        try:
            sender.send(None)
        except BaseException:  # noqa: BLE001
            pass
    finally:
        sender.close()


def _stop_workers(workers) -> None:
    for process, receiver in workers:
        receiver.close()
        if process.is_alive():
            process.terminate()
    for process, _receiver in workers:
        process.join(timeout=0.5)


def _algorithm_parallel(prob_info: dict, timelimit: float) -> dict:
    started = time.monotonic()
    deadline = started + timelimit
    try:
        best = core._trivial_feasible(prob_info)
    except Exception:  # noqa: BLE001
        best = {"operations": {}}
    best_obj = _objective(prob_info, best)

    try:
        context = multiprocessing.get_context("forkserver")
        budget = max(1.0, deadline - time.monotonic() - 4.0)
        workers = []
        # Start the majority-winning core first; both receive the same full wall budget.
        for target in (_core_worker, _access_worker):
            receiver, sender = context.Pipe(duplex=False)
            process = context.Process(target=target, args=(prob_info, budget, sender))
            process.start()
            sender.close()
            workers.append((process, receiver))
    except Exception:  # noqa: BLE001 -- restricted evaluator: preserve v99 behavior
        for process, receiver in locals().get("workers", []):
            receiver.close()
            if process.is_alive():
                process.terminate()
        remaining = max(1.0, deadline - time.monotonic())
        return _algorithm_sequential(prob_info, remaining)

    pending = {receiver: process for process, receiver in workers}
    try:
        while pending and time.monotonic() < deadline - 1.5:
            timeout = max(0.0, deadline - 1.5 - time.monotonic())
            for receiver in wait(list(pending), timeout=timeout):
                try:
                    candidate = receiver.recv()
                except (EOFError, OSError):
                    candidate = None
                process = pending.pop(receiver)
                receiver.close()
                process.join(timeout=0.2)
                if candidate is not None:
                    best, best_obj = _keep(prob_info, best, best_obj, candidate)
    finally:
        _stop_workers(workers)
    return best


def algorithm(prob_info: dict, timelimit: float) -> dict:
    if os.environ.get("OGC_PARALLEL_ARMS", "1") == "1" and timelimit >= 60.0:
        return _algorithm_parallel(prob_info, timelimit)
    return _algorithm_sequential(prob_info, timelimit)
