"""Controlled bay-0 admission/exchange portfolio for prob_22 (final causally
justified experiment in the prob_22/P3-proxy research line; see
`research/pref_regret_beam/REPORT.md` rounds 1-6 for everything this does NOT
reopen: beam ordering, regret selection, spatial diversity, parent-balanced
survivor selection, and singleton anchors are all closed and untouched).

Diagnosis this experiment acts on: the settled 885,235 solution (Z1=4, Z2=2101,
Z3=2064) has 29 blocks with positive preference deficit, almost all wanting the
SAME scarce bay (bay 0). Round 6 (singleton anchors) showed that forcing one
incoming block into bay 0 mostly fails or backfires, because it silently competes
with bay 0's EXISTING occupants for capacity/timing rather than freeing any. This
round tests the natural fix: choose the incoming block AND an outgoing victim
together, so admission is causally paired with the capacity it needs.

Candidate generation (from the settled solution ONLY, to identify commitments --
never as a base to mutate locally; every trial reconstructs from empty):
  incoming = blocks currently in bay 1 that prefer bay 0, ranked by preference
             GAIN = max(bay_preferences) - preference[1] (descending)
  outgoing = blocks currently in bay 0, ranked by preference LOSS if moved to
             bay 1 = preference[0] - preference[1] (ascending -- the best victims
             mind the swap least)
  pairs    = incoming x outgoing, scored by
             net_gain = incoming.gain - outgoing.loss (descending, primary),
             temporal overlap between the two blocks' settled intervals
             (descending, tie-break -- overlapping pairs are the ones actually
             contending for the same bay-0 capacity right now), then workload
             similarity (ascending abs difference, tie-break).

Reuses `pref_regret_beam.py` (frozen, unmodified) and
`anchor_portfolio.py`'s `construct_anchored`/`run_trial` machinery UNCHANGED --
"anchors" there is already a general dict[block_id] -> forced_bay, so an exchange
pair is just `{incoming: 0, outgoing: 1}`, no new construction mechanism needed.
Every trial is a full from-empty reconstruction (frozen plain EDD + beam=60 +
place_branch=8 + bay_sig dedup + pure cost-sort) with only those two blocks' bay
forced, followed by the real, unmodified settlement engine and the authoritative
checker.
"""

from __future__ import annotations

import json
import os
import sys
import time
from itertools import combinations

ROOT = os.path.dirname(os.path.abspath(__file__))
PRB_DIR = os.path.abspath(os.path.join(ROOT, "..", "pref_regret_beam"))
sys.path.insert(0, PRB_DIR)
SUB = os.path.abspath(os.path.join(ROOT, "..", "..", "archive/workspaces/submission_v102_router_work"))
sys.path.insert(0, SUB)

import _v95_core as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402

import anchor_portfolio as AP  # noqa: E402

SETTLED_SOL_PATH = os.path.join(PRB_DIR, "prob22_settled_885235.json")


# ---------------------------------------------------------------------------
# Candidate generation from the settled solution
# ---------------------------------------------------------------------------

def _solution_index(sol):
    """block_id -> dict(bay, entry, exit) from the settled solution's operations."""
    idx = {}
    for _t, ops in sol["operations"].items():
        for op in ops:
            bid = op["block_id"]
            rec = idx.setdefault(bid, {})
            if op["type"] == "ENTRY":
                rec["bay"] = op["bay_id"]
                rec["entry"] = int(_t)
            else:
                rec["exit"] = int(_t)
    return idx


def rank_incoming(prob, sol, bay0=0, bay1=1):
    idx = _solution_index(sol)
    out = []
    for bid, bd in enumerate(prob["blocks"]):
        rec = idx.get(bid)
        if rec is None or rec["bay"] != bay1:
            continue
        smax = max(bd["bay_preferences"])
        if bd["bay_preferences"].index(smax) != bay0:
            continue  # only blocks that actually prefer bay0
        gain = smax - bd["bay_preferences"][bay1]
        if gain <= 0:
            continue
        out.append(dict(block_id=bid, gain=gain, entry=rec["entry"], exit=rec["exit"],
                       workload=bd["workload"]))
    out.sort(key=lambda d: -d["gain"])
    return out


def rank_outgoing(prob, sol, bay0=0, bay1=1):
    idx = _solution_index(sol)
    out = []
    for bid, bd in enumerate(prob["blocks"]):
        rec = idx.get(bid)
        if rec is None or rec["bay"] != bay0:
            continue
        loss = bd["bay_preferences"][bay0] - bd["bay_preferences"][bay1]
        out.append(dict(block_id=bid, loss=loss, entry=rec["entry"], exit=rec["exit"],
                       workload=bd["workload"]))
    out.sort(key=lambda d: d["loss"])
    return out


def _overlap(a, b):
    return max(0, min(a["exit"], b["exit"]) - max(a["entry"], b["entry"]))


def rank_pairs(prob, sol, top_n=20, incoming_pool=None, outgoing_pool=None):
    incoming = rank_incoming(prob, sol)
    outgoing = rank_outgoing(prob, sol)
    inc_pool = incoming[:incoming_pool] if incoming_pool else incoming
    out_pool = outgoing[:outgoing_pool] if outgoing_pool else outgoing
    pairs = []
    for inc in inc_pool:
        for out in out_pool:
            if inc["block_id"] == out["block_id"]:
                continue
            net_gain = inc["gain"] - out["loss"]
            overlap = _overlap(inc, out)
            workload_diff = abs(inc["workload"] - out["workload"])
            pairs.append(dict(incoming=inc["block_id"], outgoing=out["block_id"],
                             incoming_gain=inc["gain"], outgoing_loss=out["loss"],
                             net_gain=net_gain, overlap=overlap,
                             workload_diff=workload_diff))
    pairs.sort(key=lambda p: (-p["net_gain"], -p["overlap"], p["workload_diff"]))
    return pairs[:top_n], incoming, outgoing


# ---------------------------------------------------------------------------
# Trial runner: reuse anchor_portfolio's construct_anchored/run_trial verbatim.
# An exchange pair is just anchors={incoming: bay0, outgoing: bay1}.
# ---------------------------------------------------------------------------

def run_exchange_trial(prob, bays, bay_weights, w1, w2, w3, incoming, outgoing,
                       bay0=0, bay1=1, construct_budget=60.0, settle_budget=60.0):
    anchors = {incoming: bay0, outgoing: bay1}
    return AP.run_trial(prob, bays, bay_weights, w1, w2, w3, anchors,
                        construct_budget=construct_budget,
                        settle_budget=settle_budget)


def moved_blocks_vs_reference(reference_sol, trial_sol):
    return AP.moved_blocks(reference_sol, trial_sol)


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def _print_trial(tag, ref_obj, result, extra=""):
    if result is None:
        print(f"{tag}: NO FEASIBLE SOLUTION {extra}")
        return None
    pct = (ref_obj - result["final"]["objective"]) / ref_obj * 100
    f = result["final"]
    print(f"{tag}: final={f['objective']:.0f} ({pct:+.2f}%) "
          f"Z1={f['obj1']} Z2={f['obj2']} Z3={f['obj3']} {extra}")
    return pct


def main(instance_path, settled_sol_path=SETTLED_SOL_PATH, top_n=20,
        construct_budget=60.0, settle_budget=60.0):
    with open(instance_path) as f:
        prob = json.load(f)
    with open(settled_sol_path) as f:
        reference_sol = json.load(f)
    reference_rc = check_feasibility(prob, reference_sol)
    ref_obj = reference_rc["objective"]
    print(f"reference (settled): obj={ref_obj:.1f} Z1={reference_rc['obj1']} "
          f"Z2={reference_rc['obj2']} Z3={reference_rc['obj3']}")

    pairs, incoming, outgoing = rank_pairs(prob, reference_sol, top_n)
    print(f"\n{len(incoming)} incoming candidates, {len(outgoing)} outgoing "
          f"candidates, {len(pairs)} ranked pairs (top {top_n} shown)")
    for p in pairs:
        print(f"  in={p['incoming']} out={p['outgoing']} "
              f"gain={p['incoming_gain']} loss={p['outgoing_loss']} "
              f"net_gain={p['net_gain']} overlap={p['overlap']} "
              f"workload_diff={p['workload_diff']:.1f}")

    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bay_weights = M._bay_weights(prob["bays"])
    w1, w2, w3 = prob["weights"]["w1"], prob["weights"]["w2"], prob["weights"]["w3"]

    print("\n=== single-exchange trials ===")
    single_results = []
    for p in pairs:
        tag = f"in={p['incoming']} out={p['outgoing']}"
        t0 = time.monotonic()
        result = run_exchange_trial(prob, bays, bay_weights, w1, w2, w3,
                                   p["incoming"], p["outgoing"],
                                   construct_budget=construct_budget,
                                   settle_budget=settle_budget)
        elapsed = time.monotonic() - t0
        moved = moved_blocks_vs_reference(reference_sol, result["sol"]) \
            if result else []
        pct = _print_trial(tag, ref_obj, result,
                          extra=f"theoretical_gain={p['net_gain']} "
                                f"moved_blocks={len(moved)} elapsed={elapsed:.1f}s")
        if result is not None:
            single_results.append(dict(pair=p, pct=pct, moved_blocks=moved, **result))

    if not single_results:
        print("\nNo feasible single-exchange trial at all -- closing prob_22/P3-"
              "proxy research.")
        return dict(pairs=pairs, single_results=[], combo_results=[],
                   overall_best=None)

    single_results.sort(key=lambda r: r["final"]["objective"])
    best_single = single_results[0]
    print(f"\nbest single exchange: in={best_single['pair']['incoming']} "
          f"out={best_single['pair']['outgoing']} -> "
          f"{best_single['final']['objective']:.0f} ({best_single['pct']:+.2f}%)")

    combo_results = []
    if best_single["pct"] >= 2.0:
        print("\n=== escalation: combining compatible exchanges ===")
        good = [r for r in single_results if r["pct"] >= 2.0]
        print(f"{len(good)} single exchanges cleared the 2% escalation threshold")
        combo_results = _escalate(prob, bays, bay_weights, w1, w2, w3, good,
                                  reference_sol, ref_obj, construct_budget,
                                  settle_budget)
    else:
        print(f"\nbest single exchange improvement {best_single['pct']:.2f}% < 2% "
              f"-- no escalation, closing prob_22/P3-proxy research per the "
              f"task's gate")

    all_results = single_results + combo_results
    overall_best = min(all_results, key=lambda r: r["final"]["objective"])
    obj = overall_best["final"]["objective"]
    pct = (ref_obj - obj) / ref_obj * 100
    print("\n=== SUMMARY ===")
    print(f"overall best: obj={obj:.0f} ({pct:+.2f}% vs {ref_obj:.0f}) "
          f"Z1={overall_best['final']['obj1']} Z2={overall_best['final']['obj2']} "
          f"Z3={overall_best['final']['obj3']}")
    print(f"clears 796,024 gate: {obj <= 796024}")
    print(f"clears 5%%-equivalent single-exchange gate (>=2%% to escalate): "
          f"{best_single['pct'] >= 2.0}")
    return dict(pairs=pairs, single_results=single_results,
               combo_results=combo_results, overall_best=overall_best)


def _time_region(pair, incoming, outgoing):
    inc = next(i for i in incoming if i["block_id"] == pair["incoming"])
    return (inc["entry"] + inc["exit"]) / 2.0


def _compatible(pair_a, pair_b):
    blocks_a = {pair_a["incoming"], pair_a["outgoing"]}
    blocks_b = {pair_b["incoming"], pair_b["outgoing"]}
    return not (blocks_a & blocks_b)  # no reused incoming/outgoing block


def _escalate(prob, bays, bay_weights, w1, w2, w3, good_singles, reference_sol,
             ref_obj, construct_budget, settle_budget):
    good_singles.sort(key=lambda r: r["final"]["objective"])
    combo_results = []
    print("\n--- two-exchange combinations (different time regions first) ---")
    tried = set()
    for r1, r2 in combinations(good_singles, 2):
        p1, p2 = r1["pair"], r2["pair"]
        if not _compatible(p1, p2):
            continue
        key = frozenset([(p1["incoming"], p1["outgoing"]),
                        (p2["incoming"], p2["outgoing"])])
        if key in tried:
            continue
        tried.add(key)
        anchors = {p1["incoming"]: 0, p1["outgoing"]: 1,
                  p2["incoming"]: 0, p2["outgoing"]: 1}
        tag = (f"in={p1['incoming']}/out={p1['outgoing']} + "
              f"in={p2['incoming']}/out={p2['outgoing']}")
        result = AP.run_trial(prob, bays, bay_weights, w1, w2, w3, anchors,
                             construct_budget=construct_budget,
                             settle_budget=settle_budget)
        pct = _print_trial(tag, ref_obj, result)
        if result is not None:
            combo_results.append(dict(pair=dict(pairs=(p1, p2)), pct=pct,
                                     moved_blocks=moved_blocks_vs_reference(
                                         reference_sol, result["sol"]), **result))
    combo_results.sort(key=lambda r: r["final"]["objective"])
    best_single_obj = min(r["final"]["objective"] for r in good_singles)
    pairs_improve_on_singles = (
        combo_results and combo_results[0]["final"]["objective"] < best_single_obj
    )
    if pairs_improve_on_singles:
        print("\n--- pairs continue improving; testing one three-exchange "
              "combination (top-3 mutually compatible singles) ---")
        combo_results.extend(_escalate_triple(prob, bays, bay_weights, w1, w2, w3,
                                             good_singles, reference_sol, ref_obj,
                                             construct_budget, settle_budget))
    return combo_results


def _escalate_triple(prob, bays, bay_weights, w1, w2, w3, good_singles,
                     reference_sol, ref_obj, construct_budget, settle_budget):
    combo_results = []
    for r1, r2, r3 in combinations(good_singles, 3):
        p1, p2, p3 = r1["pair"], r2["pair"], r3["pair"]
        if not (_compatible(p1, p2) and _compatible(p1, p3) and _compatible(p2, p3)):
            continue
        anchors = {p1["incoming"]: 0, p1["outgoing"]: 1,
                  p2["incoming"]: 0, p2["outgoing"]: 1,
                  p3["incoming"]: 0, p3["outgoing"]: 1}
        tag = (f"triple in={p1['incoming']},{p2['incoming']},{p3['incoming']} "
              f"out={p1['outgoing']},{p2['outgoing']},{p3['outgoing']}")
        result = AP.run_trial(prob, bays, bay_weights, w1, w2, w3, anchors,
                             construct_budget=construct_budget,
                             settle_budget=settle_budget)
        pct = _print_trial(tag, ref_obj, result)
        if result is not None:
            combo_results.append(dict(pair=dict(triples=(p1, p2, p3)), pct=pct,
                                     moved_blocks=moved_blocks_vs_reference(
                                         reference_sol, result["sol"]), **result))
        break  # only ONE triple, per the task's "test... only if pairs continue
              # improving" (a single confirmatory trial, not a new combinatorial
              # search)
    return combo_results


if __name__ == "__main__":
    inst = sys.argv[1]
    ref_path = sys.argv[2] if len(sys.argv) > 2 else SETTLED_SOL_PATH
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 20
    cbudget = float(sys.argv[4]) if len(sys.argv) > 4 else 60.0
    sbudget = float(sys.argv[5]) if len(sys.argv) > 5 else 60.0
    main(inst, ref_path, top_n, cbudget, sbudget)
