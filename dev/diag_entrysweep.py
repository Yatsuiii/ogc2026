"""Test the real fix: cap the candidate ENTRY times in the baseline slot search
(the profile showed check_entry is called 2.77M times -- ~28 entries per search,
most crane-blocked). A faithful drop-in for bg._find_earliest_slot that tries
only the E earliest entries. Sweep E and measure construction time, feasibility,
and FINAL tardiness at a short (180s) and mid (300s) budget on a dense instance.

Capping to early entries is aligned with the objective (earlier exit = less
tardy) and cannot produce false-feasible solutions: utils.check_feasibility is
unchanged and gates everything downstream; repair + engine recover any damage.

INST env (default 38). ES env: comma E list (default "4,6,8,12"). BUDGET env
(default 180).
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
sys.path.insert(0, SUBMISSION_DIR)

import baseline_greedy as bg  # noqa: E402
import myalgorithm  # noqa: E402
import utils  # noqa: E402

INST = os.environ.get("INST", "38")
ES = [int(s) for s in os.environ.get("ES", "4,6,8,12").split(",") if s.strip()]
BUDGET = float(os.environ.get("BUDGET", "180"))
# DYN: if set, ignore ES and run the dynamic-deadline cap once. Format
# "FRAC,TIGHT" e.g. "0.65,4" -- construction runs uncapped until FRAC*budget
# elapsed, then switches to the TIGHT cap to finish on time.
DYN = os.environ.get("DYN", "")

_ENTRY_CAP = [999_999]  # mutable box read by the patched slot finder
_DEADLINE = [None]      # monotonic time after which the tight cap kicks in
_TIGHT = [4]


def _capped_slot(new_blk, bay, placed_in_bay, schedule_in_bay, r_time, proc):
    """Faithful copy of bg._find_earliest_slot, but only the E earliest
    candidate entry times are tried (the loop already returns the first feasible
    one; capping just gives up sooner on a congested position)."""
    if _DEADLINE[0] is not None:
        cap = _TIGHT[0] if time.monotonic() > _DEADLINE[0] else 999_999
    else:
        cap = _ENTRY_CAP[0]
    candidate_entries = sorted(
        {r_time} | {e for _, e in schedule_in_bay if e > r_time})[:cap]
    for entry_candidate in candidate_entries:
        entry = max(r_time, entry_candidate)
        exit_t = entry + proc
        present_at_entry = [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a < entry < e]
        if bg.check_entry(bay, present_at_entry, new_blk, fast=True):
            continue
        present_at_exit = [new_blk] + [
            b for b, (a, e) in zip(placed_in_bay, schedule_in_bay)
            if a < exit_t < e]
        if bg.check_exit(bay, present_at_exit, new_blk, fast=True):
            continue
        s4_blocked = False
        for b_other, (a_other, e_other) in zip(placed_in_bay, schedule_in_bay):
            if a_other < entry or e_other > exit_t:
                continue
            if not bg._time_overlaps(entry, exit_t, a_other, e_other):
                continue
            if bg.check_collisions(bay, [new_blk, b_other]):
                s4_blocked = True
                break
        if s4_blocked:
            continue
        return entry, exit_t
    return None, None


def _run_one(prob, label, dyn=None):
    if dyn is not None:
        frac, tight = dyn
        _DEADLINE[0] = time.monotonic() + frac * BUDGET
        _TIGHT[0] = tight
    else:
        _DEADLINE[0] = None
        _ENTRY_CAP[0] = int(label)
    buf = StringIO()
    t0 = time.monotonic()
    with redirect_stdout(buf):
        sol = myalgorithm.algorithm(prob, BUDGET)
    wall = time.monotonic() - t0
    out = buf.getvalue()
    r = utils.check_feasibility(prob, sol)
    con = re.search(r"Phase 1 done.*elapsed=([\d.]+)s", out)
    base = re.search(r"Baseline: obj=.*elapsed=([\d.]+)s", out)
    eng = re.search(r"reinsertion engine \(([\d.]+)s budget\)", out)
    fell = "FALLBACK" if "Could not reach feasibility" in out else "ok"
    print(f"{label:>10s}  construct={con.group(1) if con else None}s  "
          f"handoff={base.group(1) if base else None}s  "
          f"engine={float(eng.group(1)) if eng else 0.0:.0f}s  [{fell}]  "
          f"feas={r['feasible']}  FINAL obj1={r.get('obj1')}  "
          f"obj={r.get('objective'):.0f}  wall={wall:.0f}s", flush=True)


def main():
    prob = json.load(open(os.path.join(INSTANCES_DIR, f"prob_{INST}.json")))
    n, nbay = len(prob["blocks"]), len(prob["bays"])
    print(f"=== prob_{INST} n={n} bays={nbay} budget={BUDGET:.0f}s  entry-cap sweep ===",
          flush=True)
    orig_slot = bg._find_earliest_slot
    bg._find_earliest_slot = _capped_slot
    try:
        if DYN:
            frac, tight = DYN.split(",")
            _run_one(prob, f"dyn{frac}/{tight}", dyn=(float(frac), int(tight)))
        else:
            for e in ES:
                _run_one(prob, str(e))
    finally:
        bg._find_earliest_slot = orig_slot


if __name__ == "__main__":
    main()
