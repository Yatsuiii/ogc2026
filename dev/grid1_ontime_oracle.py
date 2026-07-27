"""R2.4 complete frozen-neighbor on-time placement oracle (dev/V8_V95_AUDIT.md, "The
untested representation gap"). Tests the ONE gap every v8-v95 production version shares:
placement candidates are always bottom-left bounding-box CONTACT positions, capped at 16
per orientation. This oracle asks, per tardy block, with every other block frozen:

  A. does an on-time slot exist among the COMPLETE, UNCAPPED set of production bbox-contact
     positions (`bg._candidate_positions`) -- i.e. is the 16-cap itself the bottleneck?
  B. if not, does an on-time slot exist at any OTHER integer grid-step-1 position (a
     concavity/interior spot no bbox-contact rule would ever generate)?

Domain B is searched whenever domain A has no FULL-CHECK-FEASIBLE recovery (not merely no
locally-scored candidate) -- see BUG 3 below.

Grid bounds: a reference point (x, y) is valid iff x + lx0 >= 0 and x + lx1 <= bay.width
(similarly for y), i.e. x in [ceil(-lx0), floor(bay.width - lx1)]. An earlier version of
this script used `bay.width - (lx1 - lx0)` for xmax, which is bay.width - lx1 + lx0 -- wrong
whenever lx0 != 0 (routine for rotated orientations). That silently dropped 50-65% of valid
grid-step-1 positions and, for many targets, excluded the incumbent's own position from the
enumerated grid. Fixed here; guarded by a mandatory self-test (see `self_test_incumbent`).

Entry search uses `_find_earliest_slot` from a FRESH, independently loaded copy of
baseline_greedy.py (`importlib.util.spec_from_file_location` under a private module name),
not `S._py_find_earliest_slot`. That earlier "fix" was insufficient: `_py_find_earliest_slot`
is a distinct function OBJECT from the patched `_find_earliest_slot`, but its `__globals__`
IS the same shared `baseline_greedy.__dict__` that `myalgorithm` mutates on import (Python
resolves globals by NAME at call time, not by value captured at definition time) --
`myalgorithm` patches `bg.check_entry`/`bg.check_exit`/`bg.check_collisions` to its own
`_fast_*` functions too, not just `_find_earliest_slot`, so `_py_find_earliest_slot` still
ran the strict compiled-geometry checks internally despite being "a different function
object". A fresh module load gets its own independent `__dict__`, re-binding
`check_entry`/`check_exit`/`check_collisions` straight from `utils` (never mutated) at
import time. This is asserted at startup, not assumed: `_find_earliest_slot.__globals__`
must hold `utils.check_entry`/`check_exit`/`check_collisions` exactly, or the script aborts
before running anything. Acceptance never depends on any of this either way: every claimed
recovery is materialized and run through the real `check_feasibility` Stage-5 checker
(itself always authoritative, `utils.check_*` is untouched), and `_incr_feasible_insert` is
never used (known false negatives, dev/METHODS_LOG.md 2026-07-17).

Domain search returns EVERY on-time candidate in score order, not just the locally-best one:
the locally-best candidate can still fail the full checker (a discrepancy between the local
per-block view and the true Stage-5 replay), and the correct response is to try the next
candidate, not give up -- see `_first_checker_feasible`.

Usage: grid1_ontime_oracle.py <instance>:<sol_json>[,<instance>:<sol_json>...] <n_targets>
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.abspath("archive/submissions/submission_v95_dense_split15"))
import baseline_greedy as bg  # noqa: E402  (patched copy: geometry-only helpers are fine)
import myalgorithm as S  # noqa: E402
import utils  # noqa: E402
from utils import Bay, Block  # noqa: E402


def _load_fresh_baseline_greedy():
    """A genuinely independent copy of baseline_greedy.py, its own __dict__, never touched
    by myalgorithm's monkeypatching of the shared `baseline_greedy` module in sys.modules."""
    path = os.path.join(os.path.abspath("archive/submissions/submission_v95_dense_split15"), "baseline_greedy.py")
    spec = importlib.util.spec_from_file_location("baseline_greedy_oracle_fresh", path)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    g = fresh._find_earliest_slot.__globals__
    assert g["check_entry"] is utils.check_entry, "fresh module's check_entry is not utils.check_entry"
    assert g["check_exit"] is utils.check_exit, "fresh module's check_exit is not utils.check_exit"
    assert g["check_collisions"] is utils.check_collisions, \
        "fresh module's check_collisions is not utils.check_collisions"
    return fresh


_bg_fresh = _load_fresh_baseline_greedy()
_find_earliest_slot = _bg_fresh._find_earliest_slot  # authoritative Shapely slot search


def _fitting_bays_and_orients(blocks_data, bid, bays):
    bd = blocks_data[bid]
    out = []
    for j, bay in enumerate(bays):
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            if bb[2] - bb[0] <= bay.width + 1e-6 and bb[3] - bb[1] <= bay.height + 1e-6:
                out.append((j, oi))
    return out


def _grid_positions(bay, bbox):
    """Every integer (x, y) the block could occupy in this bay, grid step 1. Valid iff
    x + lx0 >= 0 and x + lx1 <= bay.width (same for y): x in [ceil(-lx0), floor(w - lx1)]."""
    lx0, ly0, lx1, ly1 = bbox
    x0 = max(0, math.ceil(-lx0 - 1e-9))
    y0 = max(0, math.ceil(-ly0 - 1e-9))
    xmax = math.floor(bay.width - lx1 + 1e-9)
    ymax = math.floor(bay.height - ly1 + 1e-9)
    return [(x, y) for x in range(x0, xmax + 1) for y in range(y0, ymax + 1)]


def self_test_incumbent(bays, blocks_data, bid, old):
    """Mandatory check: the block's OWN incumbent (x, y) must appear in the corrected grid
    for its own bay/orientation, and bay.contains_block must accept it there. A failure here
    means the grid enumeration is still wrong -- this must never be silently ignored."""
    j, oi, x, y = old["bay_id"], old["orient_idx"], old["x"], old["y"]
    bay = bays[j]
    bb = bg._block_bbox(blocks_data[bid], oi)
    in_grid = (x, y) in set(_grid_positions(bay, bb))
    blk = Block(block_id=bid, block_data=blocks_data[bid], x=x, y=y, orient_idx=oi)
    contains = bay.contains_block(blk)
    return in_grid, contains


def _search_domain_all(prob, bays, bid, bay_placed, bay_schedule, positions_fn):
    """Every on-time candidate over every fitting (bay, orient) in this domain, sorted best
    (lowest placement score) first, plus the count of positions examined."""
    blocks_data = prob["blocks"]
    bd = blocks_data[bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    workload, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
    bay_weights = [1.0] * len(bays)
    found = []
    examined = 0
    for j, oi in _fitting_bays_and_orients(blocks_data, bid, bays):
        bay = bays[j]
        bb = bg._block_bbox(bd, oi)
        for x, y in positions_fn(bay, bb, bay_placed[j]):
            blk = Block(block_id=bid, block_data=bd, x=x, y=y, orient_idx=oi)
            if not bay.contains_block(blk):
                continue
            examined += 1
            entry, exit_t = _find_earliest_slot(blk, bay, bay_placed[j], bay_schedule[j],
                                                rel, proc)
            if entry is None or entry + proc > due:
                continue  # infeasible, or only a tardy slot exists here
            score = bg._placement_score(0.0, workload, [0.0] * len(bays), j,
                                        smax - prefs[j], bay_weights, w1, w2, w3,
                                        top_y=y + bb[3])
            found.append((score, {"bay_id": j, "x": x, "y": y, "orient_idx": oi,
                                  "entry": int(entry), "exit": int(entry + proc)}))
    found.sort(key=lambda t: t[0])
    return found, examined


def _domain_a_positions(bay, bbox, placed_j):
    return bg._candidate_positions(bay.width, bay.height, placed_j, bbox)


def _domain_b_positions(bay, bbox, placed_j):
    """Every grid-step-1 position NOT already reachable as a production bbox contact."""
    seen = set(bg._candidate_positions(bay.width, bay.height, placed_j, bbox))
    for xy in _grid_positions(bay, bbox):
        if xy not in seen:
            yield xy


def _first_checker_feasible(prob, AS, PL, SC, LD, bid, candidates):
    """Try each on-time candidate in score order; materialize + full-check each; return the
    first that the real Stage-5 checker accepts (state left materialized with it), or None
    (state restored to bid-absent). A locally-scored-best candidate can still fail the real
    checker, so this must not stop at the first candidate -- BUG 3 in the prior version did."""
    for _score, cand in candidates:
        S._insert_block(cand, PL, SC, LD, prob["blocks"], AS)
        cand_sol = {"operations": S._build_operations(AS)}
        rc = S.check_feasibility(prob, cand_sol)
        if rc["feasible"]:
            return cand, rc
        S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])
    return None, None


def run_target(prob, bays, sol, bid):
    """Remove bid, freezing every other assignment; search domain A fully, keep trying its
    on-time candidates until one is checker-feasible; only if NONE of domain A's candidates
    survive the real checker, do the same over domain B."""
    sol = dict(sol)
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    AS, PL, SC, LD = S._parse_solution(prob, sol)
    w1 = prob["weights"]["w1"]
    old = dict(AS[bid])
    old_tard = max(0, old["exit"] - prob["blocks"][bid]["due_date"])
    old_wtard = w1 * old_tard

    in_grid, contains = self_test_incumbent(bays, prob["blocks"], bid, old)
    if not (in_grid and contains):
        raise AssertionError(
            f"self-test FAILED for block {bid}: incumbent ({old['x']},{old['y']}) "
            f"bay={old['bay_id']} orient={old['orient_idx']} -- in_grid={in_grid} "
            f"contains_block={contains}. Grid enumeration is still wrong.")

    base_rc = S.check_feasibility(prob, sol)
    S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])

    t0 = time.monotonic()
    cands_a, exam_a = _search_domain_all(prob, bays, bid, PL, SC, _domain_a_positions)
    best, rc = _first_checker_feasible(prob, AS, PL, SC, LD, bid, cands_a)
    domain = "production-contact"
    examined, n_full_checks = exam_a, len(cands_a)
    if best is None:
        cands_b, exam_b = _search_domain_all(prob, bays, bid, PL, SC, _domain_b_positions)
        best, rc = _first_checker_feasible(prob, AS, PL, SC, LD, bid, cands_b)
        domain = "grid-only"
        examined += exam_b
        n_full_checks += len(cands_b)
    dt = time.monotonic() - t0

    record = {
        "block_id": bid,
        "old": {"bay_id": old["bay_id"], "x": old["x"], "y": old["y"],
               "orient_idx": old["orient_idx"], "entry": old["entry"], "exit": old["exit"]},
        "old_weighted_tardiness": old_wtard,
        "examined": examined,
        "on_time_candidates_found": n_full_checks,
        "search_seconds": round(dt, 2),
        "self_test_in_grid": in_grid,
        "self_test_contains": contains,
        "recovered": best is not None,
    }
    if best is None:
        S._insert_block(old, PL, SC, LD, prob["blocks"], AS)
        record["domain"] = None
        record["objective_delta"] = 0.0
        record["z1_delta"] = 0.0
        record["weighted_tardiness_recovered"] = 0.0
        return record

    record["domain"] = domain
    record["at_release"] = best["entry"] == prob["blocks"][bid]["release_time"]
    record["new"] = best
    record["checker_feasible"] = True
    record["objective_delta"] = rc["objective"] - base_rc["objective"]
    record["z1_delta"] = rc["obj1"] - base_rc["obj1"]
    record["weighted_tardiness_recovered"] = max(0.0, old_wtard - w1 * max(
        0, best["exit"] - prob["blocks"][bid]["due_date"]))

    # Restore: put the original block back so the NEXT target starts from the clean
    # incumbent (each target is evaluated independently against the same base state).
    S._remove_block(bid, AS, PL, SC, LD, prob["blocks"])
    S._insert_block(old, PL, SC, LD, prob["blocks"], AS)
    return record


def run_instance(instance_name, sol_path, n_targets):
    prob = json.load(open(os.path.join("dev", "instances2", f"{instance_name}.json"),
                          encoding="utf-8"))
    sol = json.load(open(sol_path, encoding="utf-8"))
    sol["operations"] = dict(sorted(sol["operations"].items(), key=lambda kv: int(kv[0])))
    rc0 = S.check_feasibility(prob, sol)
    if not rc0["feasible"]:
        raise SystemExit(f"{instance_name} incumbent infeasible at stage {rc0['stage']}")

    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    w1 = prob["weights"]["w1"]
    AS, _, _, _ = S._parse_solution(prob, sol)
    tardy = sorted(
        (b for b, a in AS.items() if a["exit"] > prob["blocks"][b]["due_date"]),
        key=lambda b: -(w1 * max(0, AS[b]["exit"] - prob["blocks"][b]["due_date"])))
    targets = tardy[:n_targets]

    results = []
    for bid in targets:
        rec = run_target(prob, bays, sol, bid)
        rec["instance"] = instance_name
        results.append(rec)
        tag = rec["domain"] or "none"
        print(f"  {instance_name} block={bid:<4d} old_wtard={rec['old_weighted_tardiness']:>10,.0f} "
              f"recovered={rec['recovered']!s:<5} domain={tag:<18s} "
              f"wtard_recovered={rec['weighted_tardiness_recovered']:>10,.0f} "
              f"examined={rec['examined']:<6d} self_test=({rec['self_test_in_grid']},"
              f"{rec['self_test_contains']}) ({rec['search_seconds']}s)", flush=True)
    return {"instance": instance_name, "base_objective": rc0["objective"],
           "base_z1": rc0["obj1"], "n_tardy_total": len(tardy), "targets": results}


def main():
    spec = sys.argv[1]
    n_targets = int(sys.argv[2])
    out_path = sys.argv[3] if len(sys.argv) > 3 else "dev/grid1_ontime_oracle.json"

    rows = []
    for pair in spec.split(","):
        instance_name, sol_path = pair.split(":")
        print(f"=== {instance_name}  ({n_targets} targets) ===")
        rows.append(run_instance(instance_name, sol_path, n_targets))

    all_targets = [t for row in rows for t in row["targets"]]
    total_sampled_wtard = sum(t["old_weighted_tardiness"] for t in all_targets)
    grid_only_recovered = sum(t["weighted_tardiness_recovered"] for t in all_targets
                              if t["domain"] == "grid-only" and t["recovered"])
    prod_recovered = sum(t["weighted_tardiness_recovered"] for t in all_targets
                         if t["domain"] == "production-contact" and t["recovered"])
    pct_grid_only = 100 * grid_only_recovered / total_sampled_wtard if total_sampled_wtard else 0.0
    pct_combined = 100 * (grid_only_recovered + prod_recovered) / total_sampled_wtard \
        if total_sampled_wtard else 0.0
    self_test_failures = sum(1 for t in all_targets
                             if not (t["self_test_in_grid"] and t["self_test_contains"]))

    summary = {
        "n_targets_tested": len(all_targets),
        "total_sampled_weighted_tardiness": total_sampled_wtard,
        "production_contact_recovered": prod_recovered,
        "grid_only_recovered": grid_only_recovered,
        "pct_grid_only_recovered": pct_grid_only,
        "pct_combined_recovered": pct_combined,
        "self_test_failures": self_test_failures,
    }
    print("\n=== SUMMARY ===")
    print(f"targets tested: {summary['n_targets_tested']}")
    print(f"self-test failures (incumbent missing from its own grid): {self_test_failures}")
    print(f"total sampled weighted tardiness: {total_sampled_wtard:,.0f}")
    print(f"production-contact recovered (uncapped, cap was the blocker): "
          f"{prod_recovered:,.0f}")
    print(f"grid-only recovered (concavity/interior spot, NOT any bbox contact): "
          f"{grid_only_recovered:,.0f}")
    print(f"pct grid-only recovered: {pct_grid_only:.2f}%")
    print(f"pct combined (grid-only + production-contact) recovered: {pct_combined:.2f}%")
    if pct_grid_only >= 5.0:
        print("DECISION: PASS (>=5% grid-only/combined recovered)")
    elif pct_grid_only < 2.0:
        print("DECISION: FAIL (<2%) -- close spatial representation expansion "
              "(if >=50 targets tested)")
    else:
        print("DECISION: 2-5%% -- extend to next ten tardy blocks per instance, then decide")

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "summary": summary}, fh, indent=2, sort_keys=True)
    print(f"\nwrote {out_path}")


if __name__ == "__main__":
    main()
