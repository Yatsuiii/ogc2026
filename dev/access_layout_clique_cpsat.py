"""Strong fixed-partition position/time CP-SAT for access-layout recombination.

Collision candidate pairs are represented by optional intervals and clique NoOverlap
constraints. Direction-only crane interactions keep the exact Stage-5 inequalities. This
is equivalent to the rich candidate model on the selected positions but propagates the
dominant collision graph much more strongly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dev"))

import access_layout_cpsat as source  # noqa: E402
from cpsat_repair import _Cmp, _gate, _pair_conds  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402
from utils import Bay  # noqa: E402


def _clique_cover(vertices: list[tuple[int, int]], edges: set[tuple]) -> list[list[tuple]]:
    """Greedily cover every undirected edge with maximal-enough cliques."""
    neighbors = {vertex: set() for vertex in vertices}
    for first, second in edges:
        neighbors[first].add(second)
        neighbors[second].add(first)
    uncovered = set(edges)
    cliques = []
    while uncovered:
        first, second = max(
            uncovered,
            key=lambda edge: len(neighbors[edge[0]] & neighbors[edge[1]]),
        )
        clique = [first, second]
        common = neighbors[first] & neighbors[second]
        while common:
            candidate = max(common, key=lambda vertex: len(neighbors[vertex] & common))
            clique.append(candidate)
            common &= neighbors[candidate]
        cliques.append(clique)
        for left_index, left in enumerate(clique):
            for right in clique[left_index + 1:]:
                edge = (left, right) if left < right else (right, left)
                uncovered.discard(edge)
    return cliques


def _solve_bay(
    prob: dict,
    bay_id: int,
    original_ids: list[int],
    incumbent: dict[int, dict],
    candidates: dict[int, dict[int, list[tuple[int, int, int]]]],
    seconds: float,
    order_rank: dict[int, int] | None = None,
    free_ids: set[int] | None = None,
) -> tuple[dict[int, dict] | None, str]:
    blocks = prob["blocks"]
    bay = Bay.from_dict(prob["bays"][bay_id], bay_id)
    horizon = (
        max(max(incumbent[bid]["exit"] for bid in original_ids),
            max(blocks[bid]["due_date"] for bid in original_ids))
        + 2 * max(blocks[bid]["processing_time"] for bid in original_ids)
    )
    model = cp_model.CpModel()
    cmp = _Cmp(model)
    start, end, tardiness = {}, {}, {}
    pick, intervals = {}, {}
    vertices = []
    for bid in original_ids:
        block = blocks[bid]
        proc = int(block["processing_time"])
        start[bid] = model.NewIntVar(
            int(block["release_time"]), horizon - proc, f"s{bid}")
        end[bid] = model.NewIntVar(
            int(block["release_time"]) + proc, horizon, f"e{bid}")
        model.Add(end[bid] == start[bid] + proc)
        tardiness[bid] = model.NewIntVar(0, horizon, f"t{bid}")
        model.AddMaxEquality(
            tardiness[bid], [end[bid] - int(block["due_date"]), 0])
        options = []
        for option_index, _key in enumerate(candidates[bid][bay_id]):
            vertex = (bid, option_index)
            vertices.append(vertex)
            pick[vertex] = model.NewBoolVar(f"p{bid}_{option_index}")
            intervals[vertex] = model.NewOptionalIntervalVar(
                start[bid], proc, end[bid], pick[vertex], f"i{bid}_{option_index}")
            options.append(pick[vertex])
        model.AddExactlyOne(options)

    collision_edges: set[tuple] = set()
    direction_gates = 0
    geometry_started = time.monotonic()
    for left_index, left_id in enumerate(original_ids):
        for right_id in original_ids[left_index + 1:]:
            conditions = None
            for left_option, left_key in enumerate(candidates[left_id][bay_id]):
                left_block = source.cp_retime._blk(
                    blocks, left_id,
                    {"x": left_key[0], "y": left_key[1], "orient_idx": left_key[2]},
                )
                for right_option, right_key in enumerate(candidates[right_id][bay_id]):
                    right_block = source.cp_retime._blk(
                        blocks, right_id,
                        {"x": right_key[0], "y": right_key[1],
                         "orient_idx": right_key[2]},
                    )
                    flags = source.cp_retime._crane_flags(bay, left_block, right_block)
                    left_vertex = (left_id, left_option)
                    right_vertex = (right_id, right_option)
                    if flags[0]:
                        if (order_rank is None or free_ids is not None
                                and (left_id in free_ids or right_id in free_ids)):
                            collision_edges.add((left_vertex, right_vertex))
                        elif order_rank[left_id] < order_rank[right_id]:
                            model.Add(end[left_id] <= start[right_id]).OnlyEnforceIf(
                                [pick[left_vertex], pick[right_vertex]])
                        else:
                            model.Add(end[right_id] <= start[left_id]).OnlyEnforceIf(
                                [pick[left_vertex], pick[right_vertex]])
                        continue
                    if not any(flags[1:]):
                        continue
                    if conditions is None:
                        conditions = _pair_conds(
                            cmp,
                            start[left_id], end[left_id], left_id,
                            start[right_id], end[right_id], right_id,
                        )
                    for flag, key in zip(
                            flags[1:], ("c_be", "b_ce", "c_bx", "b_cx")):
                        if flag:
                            _gate(
                                model,
                                [pick[left_vertex], pick[right_vertex]],
                                conditions[key],
                            )
                            direction_gates += 1

    cliques = _clique_cover(vertices, collision_edges)
    for clique in cliques:
        model.AddNoOverlap([intervals[vertex] for vertex in clique])
    current_tardiness = sum(
        max(0, incumbent[bid]["exit"] - blocks[bid]["due_date"])
        for bid in original_ids
    )
    model.Add(sum(tardiness.values()) <= current_tardiness)
    model.Minimize(sum(tardiness.values()))
    for bid in original_ids:
        current = incumbent[bid]
        current_key = (
            int(current["x"]), int(current["y"]), int(current["orient_idx"]))
        for option_index, key in enumerate(candidates[bid][bay_id]):
            model.AddHint(pick[bid, option_index], int(key == current_key))
        model.AddHint(start[bid], int(current["entry"]))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = source.WORKERS
    solver.parameters.random_seed = int(os.environ.get("ALC_SEED", "1"))
    solver.parameters.cp_model_presolve = True
    status = solver.Solve(model)
    tag = (
        f"{solver.StatusName(status)} obj={solver.ObjectiveValue():.0f} "
        f"bound={solver.BestObjectiveBound():.0f} edges={len(collision_edges)} "
        f"cliques={len(cliques)} dir_gates={direction_gates} "
        f"geometry={time.monotonic() - geometry_started:.2f}s"
    )
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, tag
    result = {}
    for bid in original_ids:
        option_index = next(
            index for index in range(len(candidates[bid][bay_id]))
            if solver.Value(pick[bid, index])
        )
        x, y, orient = candidates[bid][bay_id][option_index]
        result[bid] = {
            "block_id": bid,
            "bay_id": bay_id,
            "x": x,
            "y": y,
            "orient_idx": orient,
            "entry": int(solver.Value(start[bid])),
            "exit": int(solver.Value(end[bid])),
        }
    return result, tag


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit(
            "usage: access_layout_clique_cpsat.py INSTANCE INCUMBENT SECONDS OUTPUT")
    instance_path, incumbent_path, seconds_text, output_path = sys.argv[1:]
    seconds = float(seconds_text)
    prob = json.load(open(instance_path, encoding="utf-8"))
    incumbent = source._load_assignments(prob, incumbent_path)
    if incumbent is None:
        raise RuntimeError("incumbent could not be parsed")
    source_paths = sorted(source.glob.glob(source.SOURCE_GLOB))
    for extra in (ROOT / "dev/v92/sol_v95_p26_300.json",
                  ROOT / "dev/sol_prob26_box3d.json"):
        if extra.exists():
            source_paths.append(str(extra))
    candidates, counts = source._candidate_sets(prob, incumbent, source_paths)
    order_path = os.environ.get("ALC_ORDER_SOURCE", "")
    free_top = max(0, int(os.environ.get("ALC_FREE_TOP", "0")))
    order_assignments = (
        source._load_assignments(prob, order_path) if order_path else None)
    print(
        f"cap={source.CAP} min/avg/max={min(counts)}/"
        f"{sum(counts) / len(counts):.2f}/{max(counts)} "
        f"fixed_order={bool(order_assignments)}",
        flush=True,
    )
    best = {bid: dict(assignment) for bid, assignment in incumbent.items()}
    for bay_id in range(len(prob["bays"])):
        original_ids = sorted(
            bid for bid, assignment in incumbent.items()
            if assignment["bay_id"] == bay_id
        )
        order_rank = None
        if order_assignments is not None:
            ordered = sorted(
                original_ids,
                key=lambda bid: (
                    order_assignments[bid]["entry"],
                    order_assignments[bid]["exit"], bid),
            )
            order_rank = {bid: rank for rank, bid in enumerate(ordered)}
        free_ids = set()
        if free_top:
            free_ids.update(sorted(
                original_ids,
                key=lambda bid: (
                    incumbent[bid]["exit"] - prob["blocks"][bid]["due_date"],
                    prob["blocks"][bid]["processing_time"], bid),
                reverse=True,
            )[:free_top])
        result, tag = _solve_bay(
            prob, bay_id, original_ids, incumbent, candidates,
            max(1.0, seconds / len(prob["bays"])),
            order_rank=order_rank,
            free_ids=free_ids,
        )
        print(f"bay={bay_id} {tag}", flush=True)
        if result is not None:
            best.update(result)

    incumbent_solution = {"operations": source.M._build_operations(incumbent)}
    incumbent_result = source.M.check_feasibility(prob, incumbent_solution)
    candidate_solution = {"operations": source.M._build_operations(best)}
    candidate_result = source.M.check_feasibility(prob, candidate_solution)
    print(f"checker {candidate_result}", flush=True)
    if (not candidate_result["feasible"]
            or candidate_result["objective"] >= incumbent_result["objective"]):
        candidate_solution, candidate_result = incumbent_solution, incumbent_result
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(candidate_solution, handle, separators=(",", ":"))
    print(
        f"FINAL {incumbent_result['objective']:.0f}->{candidate_result['objective']:.0f}",
        flush=True,
    )


if __name__ == "__main__":
    main()
