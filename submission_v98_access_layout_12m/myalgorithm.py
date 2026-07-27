"""Submission entry point for the validated from-empty access-graph portfolio."""

from __future__ import annotations

import signal
import time

import _access_graph as access
import _v95_core as core


# Local validation harnesses import the checker from the submission entry module.
check_feasibility = core.check_feasibility


class _Deadline(Exception):
    pass


def _alarm(_signum, _frame) -> None:
    raise _Deadline


def algorithm(prob_info: dict, timelimit: float) -> dict:
    """Construct from empty with the access portfolio and return a feasible keep-best."""
    started = time.monotonic()
    try:
        fallback = core._trivial_feasible(prob_info)
    except Exception:
        fallback = {"operations": {}}

    armed = False
    old_handler = None
    try:
        old_handler = signal.signal(signal.SIGALRM, _alarm)
        signal.setitimer(signal.ITIMER_REAL, max(0.1, timelimit - 0.5))
        armed = True
    except (AttributeError, OSError, ValueError):
        pass

    try:
        core._blk_memo.clear()
        core._base_packs.clear()
        access._reset_order_state()
        budget = max(1.0, timelimit - (time.monotonic() - started) - 1.0)
        solution, result = access.portfolio(prob_info, budget)
        if result["feasible"]:
            return solution
    except _Deadline:
        print("[Access] Hard deadline reached; returning feasible fallback.")
    except Exception as exc:
        print(f"[Access] Exception: {exc}; returning feasible fallback.")
    finally:
        if armed:
            try:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old_handler)
            except Exception:
                pass
    return fallback
