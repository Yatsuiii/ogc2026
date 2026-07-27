"""Global temporal-master decomposition (experimental, dev-only).

Audited first against archive/submissions/submission_v95_dense_split15/full_cpsat.py and rich_cpsat.py: both
are whole-instance CP-SAT models, but they include EXACT pairwise geometry from the start
(candidate x/y/orientation triples plus the Stage-5-exact _pair_conds gating), size-gated to
n<=120, and per the 2026-07-11 P2 testbed finding, behave as a REPAIR tool anchored to an
incumbent's own candidates rather than an independent global optimizer -- they cannot
propose a genuinely different basin because their candidate positions are seeded from one.
This module is deliberately NOT that: it omits x/y entirely, solving only
    bay assignment + entry/exit timing + tardiness + workload balance + preference cost
under a COARSE per-bay area-cumulative constraint (a necessary, not sufficient, condition
for real geometric feasibility) and a coarse per-bay crane-event non-overlap constraint (no
two blocks in the same bay may enter or exit at the same integer timestamp). This is also
not a repeat of the closed pure-assignment MIPs (dev/METHODS_LOG.md: conflict-min, area
balance, congestion-proxy, true-tardiness-1D bay assignment, all lost 8-26% to free search
on converged pipelines) -- those decided assignment against a STATIC proxy objective and let
a separate process work out timing; this model solves assignment and timing JOINTLY under
the real crane/capacity constraints, which is a materially richer relaxation, not a rename
of the same lever.

Realization: the master's bay assignment is taken as a HARD pin and its entry-time order as
the construction sequence; each block is placed via the real C-accelerated geometric search
(`bg._find_earliest_slot` / `bg._candidate_positions`), restricted to its assigned bay only,
using the SAME kernel v95's own baseline uses (not reimplemented). If a block cannot be
placed in its assigned bay at all, that (block, bay) pair is forbidden with a no-good cut
(`pick[b, j] == 0`) and the master is re-solved -- up to 5 rounds. No silent fallback to
ordinary construction: an unrealizable formulation after 5 rounds is reported as a geometric
obstruction and the run stops.

Usage: temporal_master.py <instance_json> <master_budget_s> [max_cut_rounds]
"""

import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.abspath("archive/submissions/submission_v95_dense_split15"))
import baseline_greedy as bg  # noqa: E402
import myalgorithm as S  # noqa: E402
from utils import Bay, Block  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

SC = 100  # preference/workload scaling for integer CP-SAT terms


def _bay_valid(blocks_data, bid, bay) -> bool:
    for oi in range(len(blocks_data[bid]["shape"])):
        bb = bg._block_bbox(blocks_data[bid], oi)
        if bb[2] - bb[0] <= bay.width + 1e-6 and bb[3] - bb[1] <= bay.height + 1e-6:
            return True
    return False


def _bbox_area(blocks_data, bid) -> float:
    bb = bg._block_bbox(blocks_data[bid], 0)
    return max(1.0, (bb[2] - bb[0]) * (bb[3] - bb[1]))


def _add_bay_constraints(model, bays, ivals):
    """Coarse bay-capacity cumulative (area present at any instant <= bay area) and crane
    non-overlap (no two blocks in the same bay enter, or exit, at the same instant) -- both
    necessary, not sufficient, conditions for real geometric feasibility."""
    for j, entries in enumerate(ivals):
        if not entries:
            continue
        bay_area = int(bays[j].width * bays[j].height)
        model.AddCumulative([iv for iv, _, _, _, _ in entries],
                            [a for _, a, _, _, _ in entries], bay_area)
        model.AddNoOverlap([ce for _, _, ce, _, _ in entries])
        model.AddNoOverlap([cx for _, _, _, cx, _ in entries])


def _add_balance_objective(model, prob_info, blocks_data, pick, tard, n, nb, w1, w2, w3):
    """Workload balance (Z2) and preference cost (Z3), same style as full_cpsat/rich_cpsat."""
    areas = [d["width"] * d["height"] for d in prob_info["bays"]]
    avg = sum(areas) / nb
    u = [avg / a for a in areas]
    maxw = sum(x["workload"] for x in blocks_data)
    cap = int(max(u) * maxw * SC) + 1
    load = []
    for j in range(nb):
        lv = model.NewIntVar(0, cap, f"L{j}")
        model.Add(lv == sum(round(u[j] * blocks_data[b]["workload"] * SC) * pick[b, j]
                            for b in range(n) if (b, j) in pick))
        load.append(lv)
    z2s = model.NewIntVar(0, cap, "z2s")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                model.Add(z2s >= load[j1] - load[j2])
    z2 = model.NewIntVar(0, int(max(u) * maxw) + 1, "z2")
    model.AddDivisionEquality(z2, z2s, SC)

    pref = [b["bay_preferences"] for b in blocks_data]
    z3 = sum(pick[b, j] * (max(pref[b]) - pref[b][j])
            for b in range(n) for j in range(nb) if (b, j) in pick)
    model.Minimize(w1 * sum(tard.values()) + w2 * z2 + w3 * z3)


def build_master(prob_info: dict, bays: list[Bay], forbidden: set[tuple[int, int]]):
    """Assignment + timing only master: no x/y. Returns (model, pick, entry, exit_, tard)."""
    blocks_data = prob_info["blocks"]
    n, nb = len(blocks_data), len(bays)
    w1, w2, w3 = (int(prob_info["weights"][k]) for k in ("w1", "w2", "w3"))
    horizon = max(b["due_date"] for b in blocks_data) + max(
        b["processing_time"] for b in blocks_data) * 3

    model = cp_model.CpModel()
    pick, entry, exit_, tard = {}, {}, {}, {}
    ivals: list[list[tuple]] = [[] for _ in range(nb)]
    for b in range(n):
        bd = blocks_data[b]
        rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
        valid_bays = [j for j in range(nb)
                     if _bay_valid(blocks_data, b, bays[j]) and (b, j) not in forbidden]
        if not valid_bays:
            return None
        opts = [model.NewBoolVar(f"p_{b}_{j}") for j in valid_bays]
        model.AddExactlyOne(opts)
        for j, v in zip(valid_bays, opts):
            pick[b, j] = v
        entry[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        exit_[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(exit_[b] >= entry[b] + proc)
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [exit_[b] - due, 0])
        tard[b] = t

        area = int(round(_bbox_area(blocks_data, b)))
        dur = model.NewIntVar(proc, horizon, f"d_{b}")
        model.Add(dur == exit_[b] - entry[b])
        for j in valid_bays:
            iv = model.NewOptionalIntervalVar(
                entry[b], dur, exit_[b], pick[b, j], f"iv_{b}_{j}")
            ce = model.NewOptionalIntervalVar(entry[b], 1, entry[b] + 1, pick[b, j],
                                              f"ce_{b}_{j}")
            cx = model.NewOptionalIntervalVar(exit_[b], 1, exit_[b] + 1, pick[b, j],
                                              f"cx_{b}_{j}")
            ivals[j].append((iv, area, ce, cx, b))

    _add_bay_constraints(model, bays, ivals)
    _add_balance_objective(model, prob_info, blocks_data, pick, tard, n, nb, w1, w2, w3)
    return model, pick, entry, exit_, tard


def solve_master(prob_info, bays, forbidden, budget, workers=8):
    built = build_master(prob_info, bays, forbidden)
    if built is None:
        return None
    model, pick, entry, exit_, tard = built
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = budget
    solver.parameters.num_search_workers = workers
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, status, None
    n = len(prob_info["blocks"])
    assign = {}
    for b in range(n):
        for j in range(len(bays)):
            if (b, j) in pick and solver.Value(pick[b, j]):
                assign[b] = {"bay_id": j, "entry": solver.Value(entry[b]),
                            "exit": solver.Value(exit_[b])}
                break
    return assign, status, solver.BestObjectiveBound(), solver.ObjectiveValue()


def realize(prob_info, bays, assign):
    """Force each block into its master bay, in master entry-time order; find real x/y/
    entry with the true geometric kernel. Returns (assignments_dict, failed_block_ids)."""
    blocks_data = prob_info["blocks"]
    n_bays = len(bays)
    bay_placed = [[] for _ in range(n_bays)]
    bay_schedule = [[] for _ in range(n_bays)]
    bay_loads = [0.0] * n_bays
    w1, w2, w3 = (prob_info["weights"][k] for k in ("w1", "w2", "w3"))
    bay_weights = [1.0] * n_bays
    # The master's own proposed entry times are geometry-free and routinely diverge from
    # what the real slot search produces, so ordering realization by them can insert a
    # block that ends up entering LATER before one that ends up entering EARLIER -- which
    # breaks the incremental crane-obstruction check's implicit invariant (each insertion
    # is checked only against blocks already present, valid only if construction proceeds
    # in true chronological order). EDD order is what v95's own baseline construction
    # trusts for that invariant with this exact kernel, so realization uses EDD too; the
    # master's contribution kept here is the BAY assignment, not the raw entry order.
    order = sorted(assign, key=lambda b: (blocks_data[b]["due_date"],
                                          blocks_data[b]["processing_time"]))
    out, failed = {}, []
    for b in order:
        j = assign[b]["bay_id"]
        bd = blocks_data[b]
        rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
        workload, prefs = bd["workload"], bd["bay_preferences"]
        smax = max(prefs)
        bay = bays[j]
        best_score, best_placement = float("inf"), None
        for oi in range(len(bd["shape"])):
            bb = bg._block_bbox(bd, oi)
            for cx, cy in bg._candidate_positions(bay.width, bay.height, bay_placed[j], bb):
                blk = Block(block_id=b, block_data=bd, x=cx, y=cy, orient_idx=oi)
                if not bay.contains_block(blk):
                    continue
                ent, ex = bg._find_earliest_slot(blk, bay, bay_placed[j], bay_schedule[j],
                                                 rel, proc)
                if ent is None:
                    continue
                score = bg._placement_score(max(0, ex - due), workload, bay_loads, j,
                                            smax - prefs[j], bay_weights, w1, w2, w3,
                                            top_y=cy + bb[3])
                if score < best_score:
                    best_score, best_placement = score, (cx, cy, oi, ent, ex)
        if best_placement is None:
            failed.append(b)
            continue
        cx, cy, oi, ent, ex = best_placement
        final_blk = Block(block_id=b, block_data=bd, x=cx, y=cy, orient_idx=oi)
        bay_placed[j].append(final_blk)
        bay_schedule[j].append((ent, ex))
        bay_loads[j] += workload
        out[b] = {"block_id": b, "bay_id": j, "x": int(round(cx)), "y": int(round(cy)),
                 "orient_idx": oi, "entry": int(round(ent)), "exit": int(round(ex))}
    return out, failed


def main():
    instance_path = sys.argv[1]
    master_budget = float(sys.argv[2])
    max_rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 5

    prob = json.load(open(instance_path, encoding="utf-8"))
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    forbidden: set[tuple[int, int]] = set()

    for rnd in range(1, max_rounds + 1):
        print(f"=== round {rnd}: solving master ({master_budget:.0f}s budget, "
              f"{len(forbidden)} forbidden pairs) ===")
        t0 = time.monotonic()
        result = solve_master(prob, bays, forbidden, master_budget)
        dt = time.monotonic() - t0
        if result is None:
            print("Master infeasible to build (some block has no valid bay left). "
                  "GEOMETRIC OBSTRUCTION -- closing.")
            return
        assign, status, bound, obj = result
        tag = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE"}.get(status, "none")
        if assign is None:
            print(f"Master solve failed (status={tag}) in {dt:.1f}s -- closing.")
            return
        print(f"  master status={tag}  bound={bound:.0f}  incumbent_obj={obj:.0f}  "
              f"({dt:.1f}s)")

        out, failed = realize(prob, bays, assign)
        if not failed:
            sol = {"operations": S._build_operations(out)}
            rc = S.check_feasibility(prob, sol)
            print(f"  realization: all {len(out)} blocks placed. "
                  f"checker feasible={rc['feasible']} objective={rc.get('objective')} "
                  f"stage={rc.get('stage')}")
            if rc["feasible"]:
                out_path = instance_path.replace(".json", "_temporal_master_realized.json")
                out_path = os.path.join("dev", os.path.basename(out_path))
                with open(out_path, "w", encoding="utf-8") as fh:
                    json.dump(sol, fh, separators=(",", ":"))
                print(f"  wrote {out_path}")
                return
            offenders = sorted({int(m) for v in rc.get("violations", [])
                               for m in re.findall(r"block (\d+)", v)})
            if not offenders:
                print("  checker infeasible with no block identifiable in violations -- "
                      "cannot derive a no-good cut. GEOMETRIC OBSTRUCTION -- closing.")
                return
            print(f"  every block found A placement, but the FULL configuration is "
                  f"checker-infeasible (stage {rc['stage']}) -- treating "
                  f"{offenders} as the failed set for a no-good cut.")
            failed = offenders
        else:
            print(f"  realization FAILED for {len(failed)} block(s): {failed[:10]}"
                  f"{'...' if len(failed) > 10 else ''}")
        for b in failed:
            forbidden.add((b, assign[b]["bay_id"]))
        print(f"  added {len(failed)} no-good cut(s), re-solving ...")

    print(f"Exhausted {max_rounds} cut-and-realize rounds without a complete feasible "
          f"realization. Reporting geometric obstruction and closing this formulation.")


if __name__ == "__main__":
    main()
