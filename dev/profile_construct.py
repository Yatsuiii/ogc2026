"""Profile the baseline construction on a dense instance to find the real
bottleneck (K tuning proved K-independent, so the cost is not the candidate
count). cProfile bg.greedyalgorithm with the fast-place patch; print the top
functions by cumulative and total time.

INST env (default 38). KFORCE env: fast-place K to force (default 4). BUDGET
env (default 400, generous so construction completes and we see Phase-1 cost).
"""
from __future__ import annotations

import cProfile
import io
import json
import os
import pstats
import sys
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, "instances2")

INST = os.environ.get("INST", "38")
KFORCE = int(os.environ.get("KFORCE", "4"))
BUDGET = float(os.environ.get("BUDGET", "400"))


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import baseline_greedy as bg
    import myalgorithm

    prob = json.load(open(os.path.join(INSTANCES_DIR, f"prob_{INST}.json")))
    n = len(prob["blocks"])

    myalgorithm._FAST_K_ACTIVE = KFORCE
    bg._candidate_positions = myalgorithm._fast_candidate_positions

    pr = cProfile.Profile()
    sink = StringIO()
    with redirect_stdout(sink):
        pr.enable()
        bg.greedyalgorithm(prob, BUDGET)
        pr.disable()

    s = io.StringIO()
    ps = pstats.Stats(pr, stream=s).sort_stats("cumulative")
    ps.print_stats(25)
    print(f"=== prob_{INST} n={n} K={KFORCE} budget={BUDGET:.0f}s :: TOP BY CUMULATIVE ===")
    print(s.getvalue())

    s2 = io.StringIO()
    ps2 = pstats.Stats(pr, stream=s2).sort_stats("tottime")
    ps2.print_stats(20)
    print("=== TOP BY TOTTIME (self time) ===")
    print(s2.getvalue())


if __name__ == "__main__":
    main()
