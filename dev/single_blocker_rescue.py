"""Single-blocker joint rescue probe.

Genuinely new relative to dev/grid1_ontime_oracle.py (frozen-neighbor, single block moved,
0/50 recovered) and prior finite-candidate CP-SAT (geometry anchored to an incumbent's own
candidates): this asks whether relaxing the "every OTHER block frozen" assumption by exactly
ONE block unlocks an on-time placement for a worst-tardy target -- full-grid target
placement PLUS one jointly displaced blocker, both full-checked together.

Method, per instance, for one target block:
  1. Reuse the corrected fresh-module Shapely geometry and grid bounds from
     dev/grid1_ontime_oracle.py (`_bg_fresh`, `_find_earliest_slot`, `_domain_a_positions`,
     `_domain_b_positions`, `_fitting_bays_and_orients`) -- no re-derivation.
  2. For every fitting (bay, orient) and every domain-A-then-B position, and every on-time
     candidate entry (release time plus same-bay exit-event times, bounded to entry+proc
     <= due), compute the EXACT obstruction set: which currently-present neighbor(s)
     individually trigger a positive check_entry/check_exit/check_collisions call against
     the candidate. The four timing gates match the official checker's Stage 2/3 inequalities
     EXACTLY -- strict on both sides (`other.entry < t < other.exit`), not `<=`: a neighbor
     entering or exiting at precisely the same instant as the candidate is deliberately
     excluded from the geometric obstruction test, same as Stage 2/3 exclude it and defer
     to Stage 5's deterministic tie-break ordering. That ordering is never approximated here
     -- every accepted candidate is materialized via `S._build_operations` (the same
     EXIT-before-ENTRY, block-id tie-break construction the real solver uses) and run
     through the full `check_feasibility` replay, so Stage 5 correctness is never assumed,
     only verified.
  3. Record an obstruction-size histogram (0, 1, 2, 3+) over every (position, entry)
     combination examined, not just the size-1 ones.
  4. For each unique single blocker, try EVERY one of its unlocking target candidates (not
     just one representative) until one succeeds. For each, remove the blocker, place the
     target, then try to re-home the blocker across ALL fitting bays and orientations (not
     only the target's bay): its own incumbent position first, then complete uncapped
     production contacts, then the full grid only if contacts fail everywhere.
  5. Full-check the COMPLETE resulting pair (target relocated + blocker rehomed, everyone
     else frozen) with the real Stage-5 checker; a pair only counts as a genuine recovery if
     it is BOTH checker-feasible AND strictly improves the complete objective. Restore the
     original incumbent after every attempt.

Usage: single_blocker_rescue.py <instance>:<sol_json>[,<instance>:<sol_json>...] [n_targets]
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath("dev"))
import grid1_ontime_oracle as G  # noqa: E402

S = G.S
bg_fresh = G._bg_fresh
find_earliest_slot = G._find_earliest_slot
utils = G.utils
Block = G.Block


def obstruction_set(bay, blocks_data, assignments, bay_id, exclude_bid, X, entry, exit_):
    """Which same-bay neighbors (excluding exclude_bid) individually trigger a positive
    check against candidate X entering at `entry`, exiting at `exit_` -- both directions
    (X obstructs neighbor, neighbor obstructs X), each tested as an isolated single-block
    call so a joint-only obstruction (needing two neighbors together) is NOT misattributed
    to either one alone. Inequalities are STRICT on both sides, matching the official
    checker's Stage 2/3 conditions exactly (`other.entry < t < other.exit`) -- a neighbor
    entering/exiting at exactly `entry` or `exit_` is excluded here too, deferred to Stage 5
    tie-break, which the final full-checker call verifies for real, never assumed."""
    same_bay = [(bid, a) for bid, a in assignments.items()
               if a["bay_id"] == bay_id and bid != exclude_bid]
    obstructors: set[int] = set()
    for bid, a in same_bay:
        eY, xY = a["entry"], a["exit"]
        Y = Block(block_id=bid, block_data=blocks_data[bid], x=a["x"], y=a["y"],
                  orient_idx=a["orient_idx"])
        if eY < entry < xY and utils.check_entry(bay, [Y], X, fast=True):
            obstructors.add(bid)
        if eY < exit_ < xY and utils.check_exit(bay, [Y], X, fast=True):
            obstructors.add(bid)
        if eY < exit_ and entry < xY and utils.check_collisions(bay, [X, Y]):
            obstructors.add(bid)
        if entry < eY < exit_ and utils.check_entry(bay, [X], Y, fast=True):
            obstructors.add(bid)
        if entry < xY < exit_ and utils.check_exit(bay, [X], Y, fast=True):
            obstructors.add(bid)
    return obstructors


def _on_time_entries(assignments, blocks_data, bid, bay_id):
    bd = blocks_data[bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    events = {rel} | {a["exit"] for a in assignments.values()
                      if a["bay_id"] == bay_id and rel < a["exit"] and a["exit"] + proc <= due}
    return sorted(events)


def find_single_blocker_candidates(prob, bays, bid, AS, PL):
    """Every (domain, bay, x, y, orient, entry, exit, blocker) with obstruction size 1, an
    obstruction-size histogram (0/1/2/"3+") over every combination examined, and the total
    examined count."""
    blocks_data = prob["blocks"]
    bd = blocks_data[bid]
    proc, due = bd["processing_time"], bd["due_date"]
    found = []
    examined = 0
    histogram = {"0": 0, "1": 0, "2": 0, "3+": 0}
    for j, oi in G._fitting_bays_and_orients(blocks_data, bid, bays):
        bay = bays[j]
        bb = bg_fresh._block_bbox(bd, oi)
        for domain_name, positions in (
            ("production-contact", G._domain_a_positions(bay, bb, PL[j])),
            ("grid-only", list(G._domain_b_positions(bay, bb, PL[j]))),
        ):
            for x, y in positions:
                blk = Block(block_id=bid, block_data=bd, x=x, y=y, orient_idx=oi)
                if not bay.contains_block(blk):
                    continue
                for entry in _on_time_entries(AS, blocks_data, bid, j):
                    exit_ = entry + proc
                    if exit_ > due:
                        continue
                    examined += 1
                    obs = obstruction_set(bay, blocks_data, AS, j, bid, blk, entry, exit_)
                    histogram[str(len(obs)) if len(obs) < 3 else "3+"] += 1
                    if len(obs) == 1:
                        found.append({"domain": domain_name, "bay_id": j, "x": x, "y": y,
                                     "orient_idx": oi, "entry": entry, "exit": exit_,
                                     "blocker": next(iter(obs))})
    return found, examined, histogram


def _try_positions(bd, blocker_id, bays, PL, SC, rel, proc, bay_id, label, position_triples):
    bay = bays[bay_id]
    for x, y, oi in position_triples:
        blk = Block(block_id=blocker_id, block_data=bd, x=x, y=y, orient_idx=oi)
        if not bay.contains_block(blk):
            continue
        entry, exit_t = find_earliest_slot(blk, bay, PL[bay_id], SC[bay_id], rel, proc)
        if entry is None:
            continue
        return {"block_id": blocker_id, "bay_id": bay_id, "x": x, "y": y,
               "orient_idx": oi, "entry": int(entry), "exit": int(entry + proc)}, label
    return None, None


def _try_domain_all_bays(bd, blocker_id, bays, PL, SC, rel, proc, fitting, label, domain_fn):
    for j, oi in fitting:
        bb = bg_fresh._block_bbox(bd, oi)
        positions = [(x, y, oi) for x, y in domain_fn(bays[j], bb, PL[j])]
        result, lbl = _try_positions(bd, blocker_id, bays, PL, SC, rel, proc, j, label, positions)
        if result is not None:
            return result, lbl
    return None, None


def try_rehome_blocker(prob, bays, PL, SC, blocker_id, old_assignment):
    """Blocker already absent from state; target already placed. Try the blocker's own
    incumbent position first (its original bay), then complete uncapped production contacts
    across ALL fitting bays/orientations, then the full grid (also all fitting bays) only if
    contacts fail everywhere."""
    blocks_data = prob["blocks"]
    bd = blocks_data[blocker_id]
    rel, proc = bd["release_time"], bd["processing_time"]
    fitting = G._fitting_bays_and_orients(blocks_data, blocker_id, bays)

    old_bay_id = old_assignment["bay_id"]
    if (old_bay_id, old_assignment["orient_idx"]) in fitting:
        result, label = _try_positions(
            bd, blocker_id, bays, PL, SC, rel, proc, old_bay_id, "incumbent",
            [(old_assignment["x"], old_assignment["y"], old_assignment["orient_idx"])])
        if result is not None:
            return result, label

    result, label = _try_domain_all_bays(bd, blocker_id, bays, PL, SC, rel, proc, fitting,
                                         "production-contact", G._domain_a_positions)
    if result is not None:
        return result, label
    return _try_domain_all_bays(bd, blocker_id, bays, PL, SC, rel, proc, fitting,
                                "grid-only", G._domain_b_positions)


def _order_candidates(cands):
    """Try production-contact before grid-only, earliest entry first, within each blocker."""
    return sorted(cands, key=lambda c: (0 if c["domain"] == "production-contact" else 1,
                                        c["entry"]))


def analyze_target(prob, bays, sol, bid):
    sol = dict(sol)
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    base_rc = S.check_feasibility(prob, sol)
    AS, PL, SC, LD = S._parse_solution(prob, sol)
    old_target = dict(AS[bid])
    in_grid, contains = G.self_test_incumbent(bays, prob["blocks"], bid, old_target)
    if not (in_grid and contains):
        raise AssertionError(f"self-test FAILED for block {bid}")

    S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])
    t0 = time.monotonic()
    candidates, examined, histogram = find_single_blocker_candidates(prob, bays, bid, AS, PL)
    dt_search = time.monotonic() - t0
    S._insert_block(old_target, PL, SC, LD, prob["blocks"], AS)

    by_blocker: dict[int, list[dict]] = {}
    for c in candidates:
        by_blocker.setdefault(c["blocker"], []).append(c)

    attempts = []
    for blocker_id, cands in by_blocker.items():
        old_blocker = dict(AS[blocker_id])
        success = None
        tried = 0
        for cand in _order_candidates(cands):
            tried += 1
            S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])
            S._remove_block(blocker_id, AS, PL, SC, LD, prob["blocks"])
            target_new = {"block_id": bid, "bay_id": cand["bay_id"], "x": cand["x"],
                         "y": cand["y"], "orient_idx": cand["orient_idx"],
                         "entry": cand["entry"], "exit": cand["exit"]}
            S._insert_block(target_new, PL, SC, LD, prob["blocks"], AS)
            rehome, label = try_rehome_blocker(prob, bays, PL, SC, blocker_id, old_blocker)
            feasible = False
            objective_delta = z1_delta = None
            if rehome is not None:
                S._insert_block(rehome, PL, SC, LD, prob["blocks"], AS)
                cand_sol = {"operations": S._build_operations(AS)}
                rc = S.check_feasibility(prob, cand_sol)
                feasible = rc["feasible"]
                if feasible:
                    objective_delta = rc["objective"] - base_rc["objective"]
                    z1_delta = rc["obj1"] - base_rc["obj1"]
                S._remove_block(blocker_id, AS, PL, SC, LD, prob["blocks"])
            S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])
            S._insert_block(old_target, PL, SC, LD, prob["blocks"], AS)
            S._insert_block(old_blocker, PL, SC, LD, prob["blocks"], AS)
            improving = feasible and objective_delta is not None and objective_delta < -1e-6
            if improving:
                success = {"target_candidate": cand, "rehomed": True, "rehome_label": label,
                          "checker_feasible": True, "objective_delta": objective_delta,
                          "z1_delta": z1_delta}
                break
        attempts.append({
            "blocker_id": blocker_id,
            "candidates_available": len(cands),
            "candidates_tried": tried,
            "found_improving_pair": success is not None,
            "result": success,
        })

    return {
        "block_id": bid,
        "base_objective": base_rc["objective"],
        "base_z1": base_rc["obj1"],
        "target_placements_examined": examined,
        "obstruction_histogram": histogram,
        "search_seconds": round(dt_search, 2),
        "unique_single_blockers": len(by_blocker),
        "target_on_time_placements_unlocked": len(candidates),
        "blockers_attempted": len(attempts),
        "blockers_rehomed": sum(1 for a in attempts if a["found_improving_pair"]),
        "checker_feasible_improving_pairs": sum(1 for a in attempts if a["found_improving_pair"]),
        "attempts": attempts,
    }


def worst_target(prob, sol):
    w1 = prob["weights"]["w1"]
    AS, _, _, _ = S._parse_solution(prob, sol)
    tardy = sorted(
        (b for b, a in AS.items() if a["exit"] > prob["blocks"][b]["due_date"]),
        key=lambda b: -(w1 * max(0, AS[b]["exit"] - prob["blocks"][b]["due_date"])))
    return tardy


def main():
    spec = sys.argv[1]
    n_targets = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    out_path = sys.argv[3] if len(sys.argv) > 3 else "dev/single_blocker_rescue.json"

    rows = []
    for pair in spec.split(","):
        instance_name, sol_path = pair.split(":")
        prob = json.load(open(os.path.join("dev", "instances2", f"{instance_name}.json"),
                              encoding="utf-8"))
        sol = json.load(open(sol_path, encoding="utf-8"))
        sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
        rc0 = S.check_feasibility(prob, sol)
        if not rc0["feasible"]:
            raise SystemExit(f"{instance_name} incumbent infeasible at stage {rc0['stage']}")
        bays = [G.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
        targets = worst_target(prob, sol)[:n_targets]
        print(f"=== {instance_name}  ({len(targets)} target(s)) ===")
        for bid in targets:
            t0 = time.monotonic()
            res = analyze_target(prob, bays, sol, bid)
            res["instance"] = instance_name
            dt = time.monotonic() - t0
            rows.append(res)
            print(f"  block={bid} examined={res['target_placements_examined']:<7d} "
                  f"histogram={res['obstruction_histogram']} "
                  f"unique_blockers={res['unique_single_blockers']:<4d} "
                  f"unlocked={res['target_on_time_placements_unlocked']:<5d} "
                  f"rehomed={res['blockers_rehomed']}/{res['blockers_attempted']} "
                  f"improving_pairs={res['checker_feasible_improving_pairs']} "
                  f"({dt:.1f}s)", flush=True)
            for a in res["attempts"]:
                if a["found_improving_pair"]:
                    r = a["result"]
                    print(f"    blocker={a['blocker_id']} tried={a['candidates_tried']}"
                          f"/{a['candidates_available']} rehome_label={r['rehome_label']} "
                          f"objective_delta={r['objective_delta']:+,.0f} "
                          f"z1_delta={r['z1_delta']:+,.0f}", flush=True)

    any_improving = any(a["found_improving_pair"] for r in rows for a in r["attempts"])
    print("\n=== SUMMARY ===")
    for r in rows:
        print(f"{r['instance']} block={r['block_id']}: examined={r['target_placements_examined']} "
              f"histogram={r['obstruction_histogram']} "
              f"unique_blockers={r['unique_single_blockers']} "
              f"unlocked={r['target_on_time_placements_unlocked']} "
              f"rehomed={r['blockers_rehomed']}/{r['blockers_attempted']} "
              f"improving_pairs={r['checker_feasible_improving_pairs']}")
        best = min((a["result"]["objective_delta"] for a in r["attempts"]
                   if a["found_improving_pair"]), default=None)
        print(f"  best objective delta: {best}")
    print(f"\nany improving feasible pair found: {any_improving}")
    if any_improving:
        print("KILL GATE: at least one target improved -> extend to top 10 tardy targets "
              "on that instance")
    else:
        print("KILL GATE: no feasible improving pair on either worst target -> stop this axis")

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "any_improving": any_improving}, fh, indent=2, sort_keys=True)
    print(f"\nwrote {out_path}")


if __name__ == "__main__":
    main()
