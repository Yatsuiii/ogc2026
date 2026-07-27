"""Composition experiment: from-empty preference-regret-beam construction, then the
proven v102 access-graph settlement engine finishes the unfinished tardiness.

Rounds 1-4 (see REPORT.md) closed the CONSTRUCTOR-SELECTION research: no ordering,
regret, spatial, or survivor-selection tweak beat plain EDD + beam=60 + `bay_sig`
dedup + pure cost-sort, which produces a RAW (unpolished) 911,901 on prob_22 --
worse overall objective than v102's 995,030 is WRONG framing; corrected framing:
911,901 < 995,030 so it is already numerically better, but the raw constructor's
Z1/Z3 split (Z1=6, Z2=2101, Z3=2064) versus v102's (Z1=2, Z2=1188, Z3=2412) shows
it reached a genuinely different, MORE preference-satisfying basin (Z3 lower) at
the cost of some unfinished tardiness (Z1 higher) and worse load balance (Z2
higher). v102's settlement machinery (`_access_graph.py`'s `settle`/`_settle_full`,
already proven to finish an independently-constructed basin for the P2 breakthrough
in `_access_graph.py`'s own history) is exactly suited to cleaning up unfinished
tardiness and load balance without touching WHICH basin (bay assignment / partition)
was chosen -- that is a property of construction, which the settlement passes never
re-decide.

This module does NOT modify the constructor (`pref_regret_beam.py`, frozen) or the
settlement engine (`_access_graph.py` / `_v95_core.py`, called read-only). It only
composes them: run the frozen plain-EDD constructor to get a raw solution, hand that
exact solution to `_access_graph.settle`, and keep-best against the authoritative
checker.

Verification (see `verify_settle_starts_from_supplied_solution` below, executed and
printed by `--verify`): `settle(prob, sol, deadline)` calls
`_reset_order_state()` + `M._order_keys.update(_solution_order_keys(sol))`, then
`_settle_full(prob, sol, deadline)`, which does
`assignments, placed, schedules, loads = M._parse_solution(prob, sol)` -- parsing
ONLY the `sol` argument passed in. Nowhere in `settle`/`_settle_full` is
`baseline_greedy` (v102's Phase-1 constructor) imported, called, or referenced, and
no other incumbent is read from disk or global state. Settlement starts only from
the supplied solution.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import _access_graph as access  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

import pref_regret_beam as P  # noqa: E402

# The frozen plain-EDD configuration that produced 911,901 (verified reproducible
# 3x across rounds 1-4). DO NOT CHANGE these values -- that research is closed.
FROZEN_CFG = dict(beam_width=60, place_branch=8, frontier_pool=1,
                  weights=(1.0, 300.0, 1.0, 1.0))

RAW_SOLUTION_PATH = os.path.join(ROOT, "prob22_raw_911901.json")


# ---------------------------------------------------------------------------
# Step 0: verify settle() starts only from the supplied solution
# ---------------------------------------------------------------------------

def verify_settle_starts_from_supplied_solution():
    src_settle = inspect.getsource(access.settle)
    src_full = inspect.getsource(access._settle_full)
    forbidden = ("baseline_greedy", "bg.", "import baseline")
    hits = [tok for tok in forbidden if tok in src_settle or tok in src_full]
    starts_from_sol = "M._parse_solution(prob, sol)" in src_full
    print("=== settle() source ===")
    print(src_settle)
    print("=== _settle_full() source (first 20 lines) ===")
    print("\n".join(src_full.splitlines()[:20]))
    print(f"\nParses ONLY the supplied `sol`: {starts_from_sol}")
    print(f"References v102 Phase-1 constructor (baseline_greedy): "
          f"{'YES -- PROBLEM' if hits else 'no'}")
    assert starts_from_sol, "settle() does not parse the supplied solution"
    assert not hits, f"settle()/_settle_full() reference v102 Phase-1: {hits}"
    print("\nVERIFIED: settlement starts only from the supplied solution and does "
          "not inject or rebuild the v102 Phase-1 incumbent.")


# ---------------------------------------------------------------------------
# Step 1-2: freeze + save/replay the raw 911,901 solution deterministically
# ---------------------------------------------------------------------------

def build_raw_solution(instance_path, budget_s=90.0, log=True):
    with open(instance_path) as f:
        prob = json.load(f)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]
    M._blk_memo.clear()
    t0 = time.monotonic()
    states = P.construct(prob, bays, bay_weights, w1, w2, w3,
                        deadline=t0 + budget_s, log=log, **FROZEN_CFG)
    elapsed = time.monotonic() - t0
    best = None
    for s in states:
        r = P.score_complete(prob, s)
        if r is None:
            continue
        obj, rc, sol = r
        if best is None or obj < best[0]:
            best = (obj, rc, sol)
    if best is None:
        raise RuntimeError("frozen plain-EDD constructor found no feasible solution")
    obj, rc, sol = best
    if log:
        print(f"raw construct: {elapsed:.1f}s -> obj={obj:.1f} Z1={rc['obj1']} "
              f"Z2={rc['obj2']} Z3={rc['obj3']}", file=sys.stderr)
    return prob, sol, rc


def save_raw_solution(prob, sol, path=RAW_SOLUTION_PATH):
    # NOTE: sort_keys=True would alphabetically resort the "operations" dict's
    # string time-keys ("10" < "3" lexicographically), scrambling the chronological
    # insertion order that check_feasibility's Stage-1 parse relies on (it processes
    # raw_operations.items() in iteration order and silently drops an EXIT seen
    # before its block's ENTRY). Must NOT sort keys here.
    with open(path, "w") as f:
        json.dump(sol, f, indent=2)


def replay_saved_solution(instance_path, path=RAW_SOLUTION_PATH):
    with open(instance_path) as f:
        prob = json.load(f)
    with open(path) as f:
        sol = json.load(f)
    rc = check_feasibility(prob, sol)
    return prob, sol, rc


# ---------------------------------------------------------------------------
# Instrumented settlement replica: identical calls to _access_graph._settle_full,
# but prints the objective after each phase so gains are attributable. Read-only
# with respect to _access_graph.py / _v95_core.py -- no engine code is modified,
# this just mirrors the same call sequence from outside for diagnostics.
# ---------------------------------------------------------------------------

def _settle_round(prob, bays, blocks, bay_weights, w1, w2, w3, assignments, placed,
                  schedules, loads, best, deadline, round_no, phase_log, log):
    """One round of eject-to-stall + xbay-relocate + deep-room -- identical calls
    to _access_graph._settle_full's loop body, split out to keep the outer driver
    under the complexity floor. Returns (best_objective, improved_this_round)."""
    improved = False
    while time.monotonic() < deadline - 1.0:
        before = best
        best = M._ejection_chain_pass(
            prob, bays, blocks, bay_weights, w1, w2, w3,
            assignments, placed, schedules, loads, best, deadline - 1.0)
        if best >= before - 1e-6:
            break
        improved = True
        phase_log.append(("eject", round_no, best))
        if log:
            print(f"    [eject r{round_no}] obj~={best:,.1f}", file=sys.stderr)
    if time.monotonic() < deadline - 1.0 and M._xbay_relocate_pass(
            prob, bays, blocks, bay_weights, w1, w2, w3,
            assignments, placed, schedules, loads, deadline - 0.5):
        improved = True
        best = M._compute_objective_approx(prob, assignments, loads, bay_weights)
        phase_log.append(("xbay", round_no, best))
        if log:
            print(f"    [xbay r{round_no}] obj~={best:,.1f}", file=sys.stderr)
    if time.monotonic() < deadline - 1.0 and M._deep_room_pass(
            prob, bays, blocks, bay_weights, w1, w2, w3,
            assignments, placed, schedules, loads, deadline - 0.5):
        improved = True
        best = M._compute_objective_approx(prob, assignments, loads, bay_weights)
        phase_log.append(("deep_room", round_no, best))
        if log:
            print(f"    [deep_room r{round_no}] obj~={best:,.1f}", file=sys.stderr)
    return M._compute_objective_approx(prob, assignments, loads, bay_weights), improved


def settle_instrumented(prob, sol, deadline, log=True):
    rc = check_feasibility(prob, sol)
    if not rc["feasible"]:
        return sol, rc, []
    access._reset_order_state()
    M._order_keys.update(access._solution_order_keys(sol))
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    blocks = prob["blocks"]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = (float(prob["weights"][k]) for k in ("w1", "w2", "w3"))
    assignments, placed, schedules, loads = M._parse_solution(prob, sol)
    best = rc["objective"]
    old = (M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME)
    M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME = 2, 12, True
    phase_log = []
    try:
        round_no = 0
        improved = True
        while improved and time.monotonic() < deadline - 1.0:
            round_no += 1
            best, improved = _settle_round(
                prob, bays, blocks, bay_weights, w1, w2, w3, assignments, placed,
                schedules, loads, best, deadline, round_no, phase_log, log)
    finally:
        M._EJECT_DEPTH, M._EJECT_K, M._EJECT_SPACE_TIME = old
    cand = {"operations": M._build_operations(assignments)}
    crc = check_feasibility(prob, cand)
    if crc["feasible"] and crc["objective"] < rc["objective"]:
        return cand, crc, phase_log
    return sol, rc, phase_log


# ---------------------------------------------------------------------------
# Diagnostic: settlement-only at fixed budgets, from the SAME saved raw solution
# ---------------------------------------------------------------------------

def run_settlement_diagnostic(instance_path, budgets=(30, 60, 120, 240)):
    prob, sol, raw_rc = replay_saved_solution(instance_path)
    print(f"Replayed raw solution: obj={raw_rc['objective']:.1f} Z1={raw_rc['obj1']} "
          f"Z2={raw_rc['obj2']} Z3={raw_rc['obj3']} feasible={raw_rc['feasible']}")
    assert raw_rc["feasible"]
    results = []
    for budget in budgets:
        M._blk_memo.clear()
        t0 = time.monotonic()
        print(f"\n--- settlement budget {budget}s ---")
        settled, rc, phase_log = settle_instrumented(prob, sol, t0 + budget)
        elapsed = time.monotonic() - t0
        print(f"budget={budget}s elapsed={elapsed:.1f}s -> obj={rc['objective']:.1f} "
              f"Z1={rc['obj1']} Z2={rc['obj2']} Z3={rc['obj3']}")
        phases_used = sorted({p[0] for p in phase_log})
        print(f"phases that produced a gain: {phases_used or 'none'}")
        results.append(dict(budget=budget, elapsed=elapsed, objective=rc["objective"],
                           obj1=rc["obj1"], obj2=rc["obj2"], obj3=rc["obj3"],
                           phases=phases_used))
    return results


# ---------------------------------------------------------------------------
# Combined run: ~40s constructor + remaining budget for settlement, hard total
# budget cap. No v102 baseline arm, no portfolio routing -- construct once with
# the frozen config, settle once with the real (unmodified) access.settle().
# ---------------------------------------------------------------------------

def run_combined(instance_path, total_budget=300.0, construct_budget=40.0, log=True):
    assert total_budget <= 300.0
    started = time.monotonic()
    prob, sol, raw_rc = build_raw_solution(instance_path, budget_s=construct_budget,
                                         log=log)
    construct_elapsed = time.monotonic() - started
    settle_deadline = started + total_budget
    if log:
        print(f"construction done at {construct_elapsed:.1f}s, "
              f"settling until {total_budget:.0f}s total budget", file=sys.stderr)
    settled_sol, settled_rc = access.settle(prob, sol, settle_deadline)
    total_elapsed = time.monotonic() - started
    # Explicit outer keep-best against the authoritative checker (settle() already
    # keep-bests internally; this is a redundant, cheap final safety check).
    raw_obj = raw_rc["objective"]
    settled_obj = settled_rc["objective"] if settled_rc["feasible"] else None
    if settled_obj is not None and settled_obj < raw_obj:
        final_sol, final_rc, source = settled_sol, settled_rc, "settled"
    else:
        final_sol, final_rc, source = sol, raw_rc, "raw"
    return dict(total_elapsed=total_elapsed, construct_elapsed=construct_elapsed,
               raw=dict(objective=raw_rc["objective"], obj1=raw_rc["obj1"],
                       obj2=raw_rc["obj2"], obj3=raw_rc["obj3"]),
               settled=dict(objective=settled_rc["objective"],
                          obj1=settled_rc["obj1"], obj2=settled_rc["obj2"],
                          obj3=settled_rc["obj3"], feasible=settled_rc["feasible"]),
               final_source=source,
               final=dict(objective=final_rc["objective"], obj1=final_rc["obj1"],
                        obj2=final_rc["obj2"], obj3=final_rc["obj3"]),
               sol=final_sol)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if cmd == "verify":
        verify_settle_starts_from_supplied_solution()
    elif cmd == "build":
        inst = sys.argv[2]
        prob, sol, rc = build_raw_solution(inst)
        save_raw_solution(prob, sol)
        print(f"saved {RAW_SOLUTION_PATH}: obj={rc['objective']:.1f} Z1={rc['obj1']} "
              f"Z2={rc['obj2']} Z3={rc['obj3']}")
    elif cmd == "diagnostic":
        inst = sys.argv[2]
        budgets = tuple(float(x) for x in sys.argv[3].split(",")) if len(sys.argv) > 3 \
            else (30, 60, 120, 240)
        run_settlement_diagnostic(inst, budgets)
    elif cmd == "combined":
        inst = sys.argv[2]
        total = float(sys.argv[3]) if len(sys.argv) > 3 else 300.0
        cbudget = float(sys.argv[4]) if len(sys.argv) > 4 else 40.0
        r = run_combined(inst, total_budget=total, construct_budget=cbudget)
        print(json.dumps({k: v for k, v in r.items() if k != "sol"}, indent=2))
    else:
        raise SystemExit(f"unknown command {cmd}")
