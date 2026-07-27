"""Direct finite depth-2 joint rescue probe: prob26 block 119 against the 10 concrete
grid-only states independently identified from single_blocker_rescue.py's size-2
obstruction-set output (blockers 3 and 97 for all 10 states; prob38 has zero size-2 states,
nothing to test there).

Target fixed placement: bay 0, orient 2, entry 17, exit 36 (on-time -- release=17,
due=36=entry+proc). The 10 grid-only (x, y) coordinates are the only free variable on the
target side; each was independently found to have obstruction set {3, 97} exactly.

For each of the 10 states:
  1. Remove blocks 119, 3, 97.
  2. Insert 119 at the fixed on-time placement (bay0/orient2/entry17/exit36, this state's x,y).
  3. Jointly re-home 3 and 97 across every fitting bay/orientation, both insertion orders
     (3 then 97, and 97 then 3).
  4. Candidate priority per blocker: incumbent (vacated) position first, then complete
     uncapped production contacts across every fitting bay, then the full grid only if
     contacts fail everywhere.
  5. Multiple candidate entries per position (release time plus every same-bay exit event
     currently present, not bounded by the blocker's own due date -- a mildly tardy blocker
     is an acceptable price if the target's tardiness elimination nets out ahead), not just
     the earliest slot.
  6. Feasibility of a (position, entry) is decided by the same strict-inequality pairwise
     obstruction test as single_blocker_rescue.py (empty obstruction set == feasible),
     reused directly, not reimplemented.
  7. Every fully feasible (blocker-3, blocker-97) combination is a candidate completion.
     None are discarded early: every one is materialized and run through the real
     `check_feasibility` checker, and the lowest complete objective among all
     checker-feasible completions is retained.

Usage: two_blocker_rescue_p26.py [out_json]
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath("dev"))
import single_blocker_rescue as SB  # noqa: E402

G = SB.G
S = SB.S
Block = SB.Block
obstruction_set = SB.obstruction_set

INSTANCE = "prob_26"
SOL_PATH = "dev/v92/sol_v95_p26_300.json"
TARGET_BID = 119
BLOCKERS = (3, 97)
TARGET_BAY = 0
TARGET_OI = 2
TARGET_ENTRY = 17
TARGET_EXIT = 36
STATES = [(105, 14), (106, 13), (106, 14), (107, 12), (107, 13),
         (107, 14), (108, 11), (108, 12), (108, 13), (109, 11)]


def candidate_positions(prob, bays, PL, bid, old_assignment):
    """(bay_id, x, y, orient) triples in priority order: incumbent first, then production
    contacts across every fitting bay, then the full grid across every fitting bay (used
    only if the caller finds nothing feasible in the earlier tiers)."""
    blocks_data = prob["blocks"]
    bd = blocks_data[bid]
    fitting = G._fitting_bays_and_orients(blocks_data, bid, bays)
    incumbent = []
    if (old_assignment["bay_id"], old_assignment["orient_idx"]) in fitting:
        incumbent = [(old_assignment["bay_id"], old_assignment["x"], old_assignment["y"],
                     old_assignment["orient_idx"])]
    production = []
    for j, oi in fitting:
        bb = SB.bg_fresh._block_bbox(bd, oi)
        production.extend((j, x, y, oi) for x, y in G._domain_a_positions(bays[j], bb, PL[j]))
    grid = []
    for j, oi in fitting:
        bb = SB.bg_fresh._block_bbox(bd, oi)
        grid.extend((j, x, y, oi) for x, y in G._domain_b_positions(bays[j], bb, PL[j]))
    return incumbent, production, grid


def feasible_completions(prob, bays, AS, bid, positions):
    """Every (position, entry) in `positions` that is fully obstruction-free against the
    CURRENT state AS (target and/or the other blocker already placed, this block absent),
    trying every same-bay event time as a candidate entry, not just the earliest slot."""
    blocks_data = prob["blocks"]
    bd = blocks_data[bid]
    proc = bd["processing_time"]
    rel = bd["release_time"]
    out = []
    for j, x, y, oi in positions:
        bay = bays[j]
        blk = Block(block_id=bid, block_data=bd, x=x, y=y, orient_idx=oi)
        if not bay.contains_block(blk):
            continue
        times = sorted({rel} | {a["exit"] for a in AS.values()
                               if a["bay_id"] == j and a["exit"] >= rel})
        for entry in times:
            exit_ = entry + proc
            obs = obstruction_set(bay, blocks_data, AS, j, bid, blk, entry, exit_)
            if not obs:
                out.append({"block_id": bid, "bay_id": j, "x": x, "y": y, "orient_idx": oi,
                           "entry": int(entry), "exit": int(exit_)})
    return out


def all_feasible(prob, bays, PL, AS, bid, old_assignment):
    """Incumbent tier, else production tier, else grid tier -- first tier with ANY
    feasible completion is used in full (every completion in that tier), later tiers
    skipped only when an earlier one is non-empty."""
    incumbent, production, grid = candidate_positions(prob, bays, PL, bid, old_assignment)
    for tier_name, positions in (("incumbent", incumbent), ("production-contact", production)):
        found = feasible_completions(prob, bays, AS, bid, positions)
        if found:
            return found, tier_name
    found = feasible_completions(prob, bays, AS, bid, grid)
    return found, "grid-only"


def try_order(prob, bays, sol, AS, PL, SC, LD, base_rc, state_xy, first_bid, second_bid):
    """One (state, order) combination: place target, jointly re-home first_bid then
    second_bid, enumerate ALL feasible completions for both, full-check every complete
    combination, return the list of checker-feasible results (each with its objective)."""
    blocks_data = prob["blocks"]
    old_first = dict(AS[first_bid])
    old_second = dict(AS[second_bid])
    old_target = dict(AS[TARGET_BID])

    S._remove_block(TARGET_BID, AS, PL, SC, LD, blocks_data)
    S._remove_block(first_bid, AS, PL, SC, LD, blocks_data)
    S._remove_block(second_bid, AS, PL, SC, LD, blocks_data)

    x, y = state_xy
    target_new = {"block_id": TARGET_BID, "bay_id": TARGET_BAY, "x": x, "y": y,
                 "orient_idx": TARGET_OI, "entry": TARGET_ENTRY, "exit": TARGET_EXIT}
    S._insert_block(target_new, PL, SC, LD, blocks_data, AS)

    first_options, first_tier = all_feasible(prob, bays, PL, AS, first_bid, old_first)
    results = []
    for first_cand in first_options:
        S._insert_block(first_cand, PL, SC, LD, blocks_data, AS)
        second_options, second_tier = all_feasible(prob, bays, PL, AS, second_bid, old_second)
        for second_cand in second_options:
            S._insert_block(second_cand, PL, SC, LD, blocks_data, AS)
            cand_sol = {"operations": S._build_operations(AS)}
            rc = S.check_feasibility(prob, cand_sol)
            if rc["feasible"]:
                results.append({
                    "state_xy": state_xy, "first_bid": first_bid, "second_bid": second_bid,
                    "first_tier": first_tier, "second_tier": second_tier,
                    "first_assignment": first_cand, "second_assignment": second_cand,
                    "objective": rc["objective"], "z1": rc["obj1"], "z2": rc["obj2"],
                    "z3": rc["obj3"],
                    "objective_delta": rc["objective"] - base_rc["objective"],
                    "z1_delta": rc["obj1"] - base_rc["obj1"],
                    "z2_delta": rc["obj2"] - base_rc["obj2"],
                    "z3_delta": rc["obj3"] - base_rc["obj3"],
                })
            S._remove_block(second_bid, AS, PL, SC, LD, blocks_data)
        S._remove_block(first_bid, AS, PL, SC, LD, blocks_data)

    S._remove_block(TARGET_BID, AS, PL, SC, LD, blocks_data)
    S._insert_block(old_target, PL, SC, LD, blocks_data, AS)
    S._insert_block(old_first, PL, SC, LD, blocks_data, AS)
    S._insert_block(old_second, PL, SC, LD, blocks_data, AS)
    return results, len(first_options)


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "dev/two_blocker_rescue_p26.json"
    prob = json.load(open(os.path.join("dev", "instances2", f"{INSTANCE}.json"),
                          encoding="utf-8"))
    sol = json.load(open(SOL_PATH, encoding="utf-8"))
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    base_rc = S.check_feasibility(prob, sol)
    if not base_rc["feasible"]:
        raise SystemExit(f"incumbent infeasible at stage {base_rc['stage']}")
    bays = [G.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    AS, PL, SC, LD = S._parse_solution(prob, sol)

    old_target = dict(AS[TARGET_BID])
    in_grid, contains = G.self_test_incumbent(bays, prob["blocks"], TARGET_BID, old_target)
    print(f"self-test on block {TARGET_BID}'s incumbent placement: "
          f"in_grid={in_grid} contains={contains}")

    all_results = []
    t0 = time.monotonic()
    for state_xy in STATES:
        for first_bid, second_bid in ((BLOCKERS[0], BLOCKERS[1]), (BLOCKERS[1], BLOCKERS[0])):
            results, n_first = try_order(prob, bays, sol, AS, PL, SC, LD, base_rc,
                                         state_xy, first_bid, second_bid)
            all_results.extend(results)
            best = min((r["objective_delta"] for r in results), default=None)
            print(f"  state={state_xy} order={first_bid}->{second_bid} "
                  f"first_options={n_first} completions={len(results)} "
                  f"best_delta={best}", flush=True)
    dt = time.monotonic() - t0

    print(f"\n=== SUMMARY ({dt:.1f}s total) ===")
    print(f"base objective: {base_rc['objective']:,.0f}  Z1={base_rc['obj1']:.0f} "
          f"Z2={base_rc['obj2']:.0f} Z3={base_rc['obj3']:.0f}")
    print(f"total checker-feasible completions found: {len(all_results)}")
    improving = [r for r in all_results if r["objective_delta"] < -1e-6]
    print(f"improving completions: {len(improving)}")
    if all_results:
        best = min(all_results, key=lambda r: r["objective"])
        print("\nBEST complete objective found (whether improving or not):")
        print(json.dumps(best, indent=2, sort_keys=True))
        if best["objective_delta"] < -1e-6:
            print("\nKILL GATE: feasible objective improvement found -> PRESERVE artifact, "
                  "investigate integration")
        else:
            print("\nKILL GATE: no improvement across all ten states and both orders -> "
                  "close this local depth-2 line")
    else:
        print("\nNo checker-feasible completion found at all.")
        print("KILL GATE: no improvement across all ten states and both orders -> "
              "close this local depth-2 line")

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"base": {"objective": base_rc["objective"], "z1": base_rc["obj1"],
                            "z2": base_rc["obj2"], "z3": base_rc["obj3"]},
                  "results": all_results}, fh, indent=2, sort_keys=True)
    print(f"\nwrote {out_path}")


if __name__ == "__main__":
    main()
