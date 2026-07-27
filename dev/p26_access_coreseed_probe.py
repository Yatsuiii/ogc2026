"""Check whether v110's core can improve a saved P26 access incumbent.

The access candidate is treated exactly as a Phase-1 baseline, so the untouched
v110 core runs its normal reinsertion, restart, retime, ejection, and polish
tail from that basin.  This is deliberately a probe, not submission wiring.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import time


def _load_submission(path: str):
    sys.path.insert(0, os.path.abspath(path))
    spec = importlib.util.spec_from_file_location("seed_submission", os.path.join(path, "myalgorithm.py"))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit("usage: p26_access_coreseed_probe.py <submission> <instance> <seed> <core_seconds>")
    submission, instance_path, seed_path, budget_text = sys.argv[1:]
    core_budget = float(budget_text)
    solver = _load_submission(submission)
    with open(instance_path, encoding="utf-8") as fh:
        problem = json.load(fh)
    with open(seed_path, encoding="utf-8") as fh:
        seed = json.load(fh)

    before = solver.check_feasibility(problem, seed)
    if not before["feasible"]:
        raise RuntimeError(f"seed is infeasible at stage {before['stage']}")

    # The access arm normally consumes about 95s of the 300s budget on P26.
    # Passing this cost preserves v110's restart/tail budget policy.
    captured = io.StringIO()
    started = time.monotonic()
    with contextlib.redirect_stdout(captured):
        result = solver.core.algorithm(problem, core_budget, seed, 95.0)
    elapsed = time.monotonic() - started
    after = solver.check_feasibility(problem, result)
    print(f"seed={before['objective']:.0f} core={after.get('objective')} "
          f"feasible={after['feasible']} elapsed={elapsed:.1f}s")
    if after["feasible"]:
        delta = after["objective"] - before["objective"]
        print(f"delta={delta:+.0f} ({100.0 * delta / before['objective']:+.2f}%) "
              f"Z1={after['obj1']:.0f} Z2={after['obj2']:.0f} Z3={after['obj3']:.0f}")
    print(captured.getvalue(), end="")


if __name__ == "__main__":
    main()
