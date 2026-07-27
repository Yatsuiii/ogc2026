"""R2.1 timing-domain coverage oracle (CODE_VERIFIED_RESEARCH_ROADMAP.md).

Read-only diagnostic, not a new heuristic. The production engine's dominant timing
kernel (`_find_earliest_slot` / the compiled `find_slot`) tests only
`{release_time} u {existing exits in the bay}` and returns the first feasible entry
from that restricted set. This script asks: for a REAL tardy block in a REAL converged
production incumbent, holding placement (bay, orientation, x, y) and every other block
fixed exactly as the engine's own reinsertion primitive would, does an EXHAUSTIVE
integer-entry-time search ever find a feasible entry EARLIER than what production
found -- i.e. does the restricted timing-event set ever discard a real improvement?

Method per block, exactly mirroring the engine's own `_try_place_block`:
  1. Remove the tardy block via `_remove_block` (same frozen-neighbor state the engine
     reinsertion primitive sees).
  2. For every (bay, orientation) production would try, generate the SAME candidate
     positions production generates (`_gen_candidates` -- placement domain is NOT
     under test here, only timing).
  3. For each candidate, get production's chosen entry via the real earliest-slot
     kernel (`bg._find_earliest_slot`, patched to the compiled version if loaded).
  4. Exhaustively test every integer entry in [release_time, production_entry) --
     exit = entry + processing_time is held fixed, isolating timing-event coverage
     per the audit's own restriction. Any entry earlier than production's is by
     construction feasibility-relevant: exit scales monotonically with entry, so an
     earlier feasible entry can only tie or strictly reduce tardiness, never miss a
     real improvement by stopping early.
  5. Any integer entry that `_incr_feasible_insert` accepts is confirmed with the
     FULL authoritative `check_feasibility` on the complete reconstructed solution
     before being counted as a real recovery (never trust the incremental check alone
     for a positive claim).

Usage: PYTHONHASHSEED=0 python3 dev/oracle_timing.py <sub_dir> <instance_json> <budget_s>
       [max_targets]
"""
from __future__ import annotations

import json
import sys
import time

sub, inst_path, budget_s = sys.argv[1], sys.argv[2], float(sys.argv[3])
max_targets = int(sys.argv[4]) if len(sys.argv) > 4 else 40

sys.path.insert(0, sub)
import baseline_greedy as bg  # noqa: E402
import myalgorithm as top  # noqa: E402
from utils import Bay  # noqa: E402

try:
    import _v95_core as M  # noqa: E402  -- router-style submission (v9x/v10x lineage)
except ImportError:
    import myalgorithm as M  # noqa: E402  -- flat submission (myalgorithm IS the engine)


def _candidates_for_block(bay: Bay, blk_data: dict, bay_placed_j: list) -> list[tuple]:
    """Exact production candidate domain for one bay: every (orient, x, y) production
    would generate, in production's own order. Mirrors `_try_place_block`'s loop."""
    out = []
    aabbs = [b.bounding_rect() for b in bay_placed_j]
    for oi in range(len(blk_data["shape"])):
        bb = bg._block_bbox(blk_data, oi)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        if bw > bay.width + 1e-6 or bh > bay.height + 1e-6:
            continue
        for (px, py) in M._gen_candidates(bay, bay_placed_j, aabbs, bb):
            out.append((oi, bb, px, py))
    return out


def _production_entry(new_bb: tuple, px: int, py: int, oi: int, bid: int, blk_data: dict,
                      bay: Bay, bay_placed_j: list, bay_schedule_j: list,
                      r_time: int, proc: int):
    from utils import Block
    blk = Block(bid, blk_data, px, py, oi)
    if not bay.contains_block(blk):
        return None
    slot = bg._find_earliest_slot(blk, bay, bay_placed_j, bay_schedule_j, r_time, proc)
    if slot is None or slot[0] is None:
        return None
    return int(slot[0]), int(slot[1])


def audit_instance(prob: dict, engine_budget: float, cap: int, audit_budget: float) -> dict:
    started = time.monotonic()
    sol = top.algorithm(prob, engine_budget)
    rc = M.check_feasibility(prob, sol)
    if not rc["feasible"]:
        return {"error": "production incumbent infeasible", "instance": prob.get("name")}

    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    blocks_data = prob["blocks"]
    assignments, bay_placed, bay_schedule, bay_loads = M._parse_solution(prob, sol)
    tardy = sorted(
        (bid for bid, a in assignments.items() if a["exit"] > blocks_data[bid]["due_date"]),
        key=lambda b: -(assignments[b]["exit"] - blocks_data[b]["due_date"]),
    )[:cap]

    report = {
        "instance": prob.get("name"),
        "n_blocks": len(blocks_data),
        "production_objective": rc["objective"],
        "production_obj1_tardiness": rc["obj1"],
        "tardy_total": sum(1 for a in assignments.values()
                           if a["exit"] > blocks_data[a["block_id"]]["due_date"]),
        "tardy_sampled": len(tardy),
        "candidates_tested": 0,
        "entries_tested": 0,
        "recoveries": [],
        "elapsed_engine_s": round(time.monotonic() - started, 1),
    }

    audit_start = time.monotonic()
    for bid in tardy:
        if time.monotonic() - audit_start > audit_budget:
            report["stopped_early"] = True
            break
        blk_data = blocks_data[bid]
        r_time, proc = blk_data["release_time"], blk_data["processing_time"]
        removed = M._remove_block(bid, assignments, bay_placed, bay_schedule, bay_loads, blocks_data)

        for j, bay in enumerate(bays):
            for oi, bb, px, py in _candidates_for_block(bay, blk_data, bay_placed[j]):
                prod = _production_entry(bb, px, py, oi, bid, blk_data, bay,
                                         bay_placed[j], bay_schedule[j], r_time, proc)
                if prod is None:
                    continue
                e_prod, x_prod = prod
                report["candidates_tested"] += 1
                for t in range(r_time, e_prod):
                    report["entries_tested"] += 1
                    cand = {"block_id": bid, "bay_id": j, "x": px, "y": py,
                           "orient_idx": oi, "entry": t, "exit": t + proc}
                    if not M._incr_feasible_insert(prob, bays, assignments, bid, cand):
                        continue
                    trial = dict(assignments)
                    trial[bid] = cand
                    trial_sol = {"operations": M._build_operations(trial)}
                    trc = M.check_feasibility(prob, trial_sol)
                    if trc["feasible"] and trc["objective"] < rc["objective"] - 1e-6:
                        report["recoveries"].append({
                            "block_id": bid, "bay": j, "orient": oi, "x": px, "y": py,
                            "production_entry": e_prod, "recovered_entry": t,
                            "objective_delta": trc["objective"] - rc["objective"],
                        })
                        break  # one confirmed recovery per candidate is enough signal
                else:
                    continue
                break  # this candidate already recovered; move to next (bay, orient)

        M._insert_block(removed, bay_placed, bay_schedule, bay_loads, blocks_data, assignments)

    report["elapsed_audit_s"] = round(time.monotonic() - audit_start, 1)
    return report


def main() -> None:
    with open(inst_path, encoding="utf-8") as fh:
        prob = json.load(fh)
    engine_budget = max(20.0, budget_s * 0.4)
    audit_budget = max(10.0, budget_s - engine_budget)
    report = audit_instance(prob, engine_budget, max_targets, audit_budget)
    print(json.dumps(report, indent=2))
    n_rec = len(report.get("recoveries", []))
    print(f"\nSUMMARY: instance={report.get('instance')} tardy_sampled={report.get('tardy_sampled')} "
          f"candidates_tested={report.get('candidates_tested')} "
          f"entries_tested={report.get('entries_tested')} recoveries={n_rec}", flush=True)


if __name__ == "__main__":
    main()
