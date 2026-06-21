"""Diagnose where the budget goes on the dense set-2 instances that fall into
the trivial fallback (huge tardiness). For each named instance we run the real
algorithm at BUDGET seconds, tee the [Alg] phase markers with a wall-clock
offset so we can see how long Phase 1 (baseline+repair) vs the engine took, and
report the final obj1 (tardiness) -- the term that decides whether we escaped
the fallback (w1=13333 dwarfs the others).

INSTS env: comma list like "27,38". BUDGET env: seconds (default 300).
Writes nothing; prints a per-instance trace to stdout.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))

BUDGET = float(os.environ.get("BUDGET", "300"))
INSTS = [s.strip() for s in os.environ.get("INSTS", "27,38").split(",") if s.strip()]


class _Tee(io.StringIO):
    """Capture algorithm stdout while prefixing [Alg] lines with a wall offset."""

    def __init__(self, t0: float):
        super().__init__()
        self._t0 = t0

    def write(self, s: str) -> int:
        if "[Alg]" in s:
            for line in s.splitlines():
                if "[Alg]" in line:
                    sys.__stdout__.write(
                        f"    +{time.monotonic() - self._t0:6.1f}s {line}\n")
            sys.__stdout__.flush()
        return len(s)


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    for name in INSTS:
        path = os.path.join(INSTANCES_DIR, f"prob_{name}.json")
        prob = json.load(open(path))
        nb, nbay = len(prob["blocks"]), len(prob["bays"])
        w1 = prob.get("weights", {}).get("w1", 1.0)
        print(f"\n=== prob_{name}  blocks={nb} bays={nbay} w1={w1} "
              f"budget={BUDGET:.0f}s ===", flush=True)

        t0 = time.monotonic()
        old = sys.stdout
        sys.stdout = _Tee(t0)
        try:
            sol = myalgorithm.algorithm(prob, BUDGET)
        finally:
            sys.stdout = old
        elapsed = time.monotonic() - t0

        r = utils.check_feasibility(prob, sol)
        feas = r["feasible"]
        obj = r.get("objective")
        obj1 = r.get("obj1")
        verdict = "REAL" if (obj1 is not None and obj1 < 10_000) else "FALLBACK?"
        ostr = f"{obj:.0f}" if obj is not None else "N/A"
        o1str = f"{obj1:.0f}" if obj1 is not None else "N/A"
        print(f"  -> feasible={feas} obj={ostr} tardiness(obj1)={o1str} "
              f"[{verdict}] wall={elapsed:.1f}s", flush=True)


if __name__ == "__main__":
    main()
