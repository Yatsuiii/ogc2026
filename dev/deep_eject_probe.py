"""Run repeated deep-ejection sweeps from a saved feasible incumbent."""

import json
import os
import sys
import time


sub, instance_path, solution_path = sys.argv[1:4]
budget = float(sys.argv[4])
depth = int(sys.argv[5])
width = int(sys.argv[6])
output_path = sys.argv[7]

sys.path.insert(0, os.path.abspath(sub))
import myalgorithm as solver  # noqa: E402


rank_mode = os.environ.get("EJECT_RANK", "workload")
if rank_mode != "workload":
    def ranked_obstructors(bid, assignments, blocks_data, cap):
        assignment = assignments[bid]
        bay_id = assignment["bay_id"]
        release = blocks_data[bid]["release_time"]
        entry = assignment["entry"]
        obstructors = [
            oid for oid, other in assignments.items()
            if oid != bid and other["bay_id"] == bay_id
            and other["exit"] > release and other["entry"] < entry
        ]

        def rank(oid):
            other = assignments[oid]
            overlap = max(
                0, min(other["exit"], entry) - max(other["entry"], release))
            slack = blocks_data[oid]["due_date"] - other["exit"]
            workload = blocks_data[oid]["workload"]
            if rank_mode == "slack":
                return (-slack, -overlap, -workload)
            if rank_mode == "overlap":
                return (-overlap, -workload, -slack)
            if rank_mode == "space_time":
                return (-(overlap * workload), -slack)
            raise ValueError(f"unknown EJECT_RANK={rank_mode}")

        obstructors.sort(key=rank)
        return obstructors[:cap]

    solver._chain_obstructors = ranked_obstructors


shadow_stats = [0, 0]
if os.environ.get("SHADOW_SCAN", "0") == "1":
    production_scan = solver._scan_candidates

    def shadow_scan(candidates, bid, blk_data, j, oi, bb, bay, placed_j,
                    sched_j, r_time, proc, due, workload, pref_penalty,
                    bay_loads, bay_weights, w1, w2, w3, best_score,
                    best_assign):
        batch = production_scan(
            candidates, bid, blk_data, j, oi, bb, bay, placed_j, sched_j,
            r_time, proc, due, workload, pref_penalty, bay_loads, bay_weights,
            w1, w2, w3, best_score, best_assign,
        )
        base = solver._base_pack(bid, blk_data, oi)
        if base is None:
            return batch
        try:
            packed = [block._cslot for block in placed_j]
        except AttributeError:
            packed = [solver._cslot_pack(block) for block in placed_j]
        virtual = solver._scan_virtual(
            candidates, base, packed, bid, blk_data, j, oi, bb, bay,
            placed_j, sched_j, r_time, proc, due, workload, pref_penalty,
            bay_loads, bay_weights, w1, w2, w3, best_score, best_assign,
            find_at=solver._fs_find_at,
        )
        shadow_stats[0] += 1
        if batch != virtual:
            shadow_stats[1] += 1
        return batch

    solver._scan_candidates = shadow_scan


with open(instance_path, encoding="utf-8") as handle:
    problem = json.load(handle)
with open(solution_path, encoding="utf-8") as handle:
    solution = json.load(handle)
# The run harness writes JSON with sorted string keys; restore chronological
# insertion order for the local checker, which consumes EXIT after ENTRY.
solution["operations"] = dict(
    sorted(solution["operations"].items(), key=lambda item: int(item[0]))
)

result = solver.check_feasibility(problem, solution)
if not result["feasible"]:
    raise SystemExit(
        f"input solution is infeasible at stage {result['stage']}: "
        f"{result.get('violations', [])[:5]}"
    )

bays = [solver.Bay.from_dict(data, index)
        for index, data in enumerate(problem["bays"])]
blocks = problem["blocks"]
bay_weights = solver._bay_weights(problem["bays"])
w1 = problem["weights"]["w1"]
w2 = problem["weights"]["w2"]
w3 = problem["weights"]["w3"]
assignments, placed, schedule, loads = solver._parse_solution(problem, solution)

deadline = time.monotonic() + budget
best = result["objective"]
old_depth, old_width = solver._EJECT_DEPTH, solver._EJECT_K
solver._EJECT_DEPTH, solver._EJECT_K = depth, width
passes = 0
try:
    while time.monotonic() < deadline - 1.0:
        before = best
        best = solver._ejection_chain_pass(
            problem, bays, blocks, bay_weights, w1, w2, w3,
            assignments, placed, schedule, loads, best, deadline - 1.0,
        )
        passes += 1
        if best >= before - 1e-6:
            break
finally:
    solver._EJECT_DEPTH, solver._EJECT_K = old_depth, old_width

candidate = {"operations": solver._build_operations(assignments)}
final = solver.check_feasibility(problem, candidate)
if not final["feasible"]:
    raise SystemExit(f"candidate is infeasible at stage {final['stage']}")

with open(output_path, "w", encoding="utf-8") as handle:
    json.dump(candidate, handle, separators=(",", ":"))

print(
    f"passes={passes} depth={depth} width={width} "
    f"obj={result['objective']:.1f}->{final['objective']:.1f} "
    f"delta={final['objective'] - result['objective']:+.1f} "
    f"Z1={result['obj1']:.1f}->{final['obj1']:.1f}"
)
if shadow_stats[0]:
    print(f"shadow_calls={shadow_stats[0]} mismatches={shadow_stats[1]}")
