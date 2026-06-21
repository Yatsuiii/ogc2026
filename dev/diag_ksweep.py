"""End-to-end K sweep on a dense instance: for each fast-place cap K, run the
full pipeline at BUDGET seconds and report how much budget the engine got
(handoff time) and the FINAL tardiness (obj1) -- the leaderboard-relevant
number. Tests the bet that a smaller K finishes construction faster and lets
the engine recover the slightly worse packing for a net-lower final tardiness.

INST env: single instance like "38" (default). KS env: comma K list
(default "4,5,6,7"). BUDGET env (default 300).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
INSTANCES_DIR = os.path.join(HERE, "instances2")

INST = os.environ.get("INST", "38")
KS = [int(s) for s in os.environ.get("KS", "4,5,6,7").split(",") if s.strip()]
BUDGET = float(os.environ.get("BUDGET", "300"))


def main():
    sys.path.insert(0, SUBMISSION_DIR)
    import myalgorithm
    import utils

    prob = json.load(open(os.path.join(INSTANCES_DIR, f"prob_{INST}.json")))
    n, nbay = len(prob["blocks"]), len(prob["bays"])
    print(f"=== prob_{INST} n={n} bays={nbay} budget={BUDGET:.0f}s ===", flush=True)

    for k in KS:
        myalgorithm._FAST_K = k
        buf = StringIO()
        t0 = time.monotonic()
        with redirect_stdout(buf):
            sol = myalgorithm.algorithm(prob, BUDGET)
        wall = time.monotonic() - t0
        out = buf.getvalue()
        r = utils.check_feasibility(prob, sol)

        eng = re.search(r"reinsertion engine \(([\d.]+)s budget\)", out)
        eng_budget = float(eng.group(1)) if eng else 0.0
        base = re.search(r"Baseline: obj=.*elapsed=([\d.]+)s", out)
        base_t = float(base.group(1)) if base else None
        con = re.search(r"Phase 1 done.*elapsed=([\d.]+)s", out)
        con_t = float(con.group(1)) if con else None
        wall_hit = "HARD_ALARM" if "Hard deadline hit" in out else (
            "FALLBACK" if "Could not reach feasibility" in out else "ok")
        repaired = "repair_ok" if "Targeted repair succeeded" in out else (
            "repair_run" if "running targeted repair" in out else "no_repair")
        print(f"K={k:2d}  construct={con_t}s  handoff={base_t}s  engine={eng_budget:.0f}s"
              f"  [{wall_hit}/{repaired}]  feas={r['feasible']}  FINAL obj1={r.get('obj1')}"
              f"  obj={r.get('objective'):.0f}  wall={wall:.0f}s", flush=True)


if __name__ == "__main__":
    main()
