"""Isolate the baseline's Phase-1 construction time (place every block once,
budget-independent) from its Phase-2 repair time, for the dense set-2 instances.
This tells us how much of the long Phase-1 wall is irreducible construction vs
the budget-governed repair loop we could cut short to hand off to the engine.

Calls bg.greedyalgorithm directly with the fast-place patch (same swap
_run_baseline uses) so we measure exactly what the real pipeline measures, but
without myalgorithm's SIGALRM so construction can run to completion.

INSTS env: comma list (default "27,38"). BUDGET env (default 300).
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
from contextlib import redirect_stdout

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, "instances2")

BUDGET = float(os.environ.get("BUDGET", "300"))
INSTS = [s.strip() for s in os.environ.get("INSTS", "27,38").split(",") if s.strip()]


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import baseline_greedy as bg
    import myalgorithm  # for _fast_candidate_positions + knobs
    import utils

    for name in INSTS:
        prob = json.load(open(os.path.join(INSTANCES_DIR, f"prob_{name}.json")))
        n = len(prob["blocks"])
        nbay = len(prob["bays"])

        # Apply the same fast-place swap _run_baseline uses.
        myalgorithm._FAST_K_ACTIVE = max(6, min(myalgorithm._FAST_K, 1800 // max(n, 1)))
        orig = bg._candidate_positions
        bg._candidate_positions = myalgorithm._fast_candidate_positions

        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                sol = bg.greedyalgorithm(prob, BUDGET)
        finally:
            bg._candidate_positions = orig
            myalgorithm._FAST_K_ACTIVE = myalgorithm._FAST_K
        out = buf.getvalue()

        p1 = re.search(r"Phase 1 done.*elapsed=([\d.]+)s", out)
        done = re.search(r"Done.*elapsed=([\d.]+)s", out)
        p1s = float(p1.group(1)) if p1 else None
        totals = float(done.group(1)) if done else None
        p2s = (totals - p1s) if (p1s is not None and totals is not None) else None

        r = utils.check_feasibility(prob, sol)
        kused = max(6, min(myalgorithm._FAST_K, 1800 // max(n, 1)))
        print(f"prob_{name:>2s} n={n:3d} bays={nbay} K={kused:2d}  "
              f"construct(P1)={p1s if p1s is None else round(p1s,1)}s  "
              f"repair(P2)={p2s if p2s is None else round(p2s,1)}s  "
              f"feas={r['feasible']} obj1={r.get('obj1')}", flush=True)


if __name__ == "__main__":
    main()
