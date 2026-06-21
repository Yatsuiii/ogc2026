"""Trustworthy engine measurement: run the real pipeline N times per config on a
set of instances and report mean/min/max objective + tardiness. Built because the
engine is iteration-bound -- a single run on a loaded machine is meaningless
(prob_38 swung 7k->18k tardiness from CPU contention alone). Run this with the
machine otherwise IDLE (browser closed) so the numbers reflect the algorithm, not
the load.

Each config is a name + dict of env overrides applied to myalgorithm's module
globals before the run (so we A/B engine knobs without touching the shipped
defaults / v9). Local runs are Gurobi-free regardless (size-limited license), so
these numbers match what v9 does on the server.

Env:
  INSTS   comma instance ids (default "31,38")   DIR  instance dir (default instances2)
  BUDGET  seconds per run (default 300)           REPS number of repeats (default 3)
  CONFIGS comma config names from CONFIGS below (default "base")
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(__file__)
SUBMISSION_DIR = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUBMISSION_DIR)

import myalgorithm  # noqa: E402
import utils  # noqa: E402

INSTS = [s.strip() for s in os.environ.get("INSTS", "31,38").split(",") if s.strip()]
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BUDGET = float(os.environ.get("BUDGET", "300"))
REPS = int(os.environ.get("REPS", "3"))

# Each config maps myalgorithm module-global name -> value, applied before each
# run and restored after. "base" = shipped defaults (= v9). The rest A/B the
# existing engine knobs (tuned for the OLD set; set-2 may want different) -- all
# zero-code-risk. Add code-experiment configs here once those are env-gated too.
CONFIGS: dict[str, dict] = {
    "base":        {},
    "no_restarts": {"_RESTARTS": False},   # skip Phase-4; all budget to the engine
    "no_plateau":  {"_PLATEAU": False},     # grind each regime, no early yield
    "slice_full":  {"_ITER_SLICE": 1.0},    # one outer iteration may use whole budget
    "no_bestseen": {"_BEST_SEEN": False},   # sanity: confirm best-seen helps
    "reseq_on":   {"_RESEQ": True},           # whole-bay EDD re-sequence pass (v11 experiment)
    "eject_on":   {"_EJECT": True},           # bounded-depth ejection chain (v11 experiment)
    "pref_off":   {"_PREF_RELOC": False},     # disable preference-relocation pass (A/B the Z3 lever)
    "cand32":     {"_MAX_CANDIDATES_PER_ORIENT": 32},   # deeper per-move pack search (realizer lever)
    "cand64":     {"_MAX_CANDIDATES_PER_ORIENT": 64},
    "cand128":    {"_MAX_CANDIDATES_PER_ORIENT": 128},
}
WANT = [c.strip() for c in os.environ.get("CONFIGS", "base").split(",") if c.strip()]


def _run(prob) -> tuple[bool, float | None, float | None]:
    with redirect_stdout(StringIO()):
        sol = myalgorithm.algorithm(prob, BUDGET)
        r = utils.check_feasibility(prob, sol)
    return r["feasible"], r.get("objective"), r.get("obj1")


def main():
    print(f"=== measure: budget={BUDGET:.0f}s reps={REPS} configs={WANT} ===", flush=True)
    for name in INSTS:
        prob = json.load(open(os.path.join(DIR, f"prob_{name}.json")))
        nb, nbay = len(prob["blocks"]), len(prob["bays"])
        print(f"\nprob_{name} (b{nb}/{nbay}):", flush=True)
        for cfg in WANT:
            overrides = CONFIGS.get(cfg, {})
            saved = {k: getattr(myalgorithm, k) for k in overrides}
            for k, v in overrides.items():
                setattr(myalgorithm, k, v)
            try:
                o1s = []
                for _ in range(REPS):
                    t = time.monotonic()
                    feas, obj, o1 = _run(prob)
                    el = time.monotonic() - t
                    if not feas:
                        o1 = float("inf")
                    o1s.append(o1 if o1 is not None else float("inf"))
                    print(f"    [{cfg}] obj1={o1} ({el:.0f}s)", flush=True)
            finally:
                for k, v in saved.items():
                    setattr(myalgorithm, k, v)
            finite = [x for x in o1s if x != float("inf")]
            if finite:
                print(f"  {cfg:16s} obj1 mean={statistics.mean(finite):.0f} "
                      f"min={min(finite):.0f} max={max(finite):.0f} "
                      f"(n={len(finite)}/{REPS} feasible)", flush=True)
            else:
                print(f"  {cfg:16s} ALL INFEASIBLE", flush=True)
    print("\n=== DONE ===", flush=True)


if __name__ == "__main__":
    main()
