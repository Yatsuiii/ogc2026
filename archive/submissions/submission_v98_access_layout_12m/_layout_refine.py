"""Bounded fixed-order position/time refinement for access-graph incumbents."""

from __future__ import annotations

import os
import time

import baseline_greedy as bg
import cp_retime
from cpsat_repair import _Cmp, _gate, _pair_conds
from ortools.sat.python import cp_model
from utils import Bay

import _v95_core as M


CAP = max(1, int(os.environ.get("AG_LAYOUT_CAP", "3")))
ITERATIONS = max(1, int(os.environ.get("AG_LAYOUT_ITERS", "1")))
WORKERS = max(1, int(os.environ.get("AG_LAYOUT_WORKERS", "4")))


def _pair_weight(first: dict, second: dict) -> int:
    overlap = max(
        0,
        min(int(first["due_date"]), int(second["due_date"]))
        - max(int(first["release_time"]), int(second["release_time"])),
    )
    return 1 + overlap


def _position_risk(
    prob: dict,
    bays: list[Bay],
    incumbent: dict[int, dict],
    bid: int,
    key: tuple[int, int, int],
) -> int:
    bay_id = incumbent[bid]["bay_id"]
    bay = bays[bay_id]
    block = cp_retime._blk(
        prob["blocks"], bid,
        {"x": key[0], "y": key[1], "orient_idx": key[2]},
    )
    risk = 0
    for other_id, other in incumbent.items():
        if other_id == bid or other["bay_id"] != bay_id:
            continue
        other_block = cp_retime._blk(prob["blocks"], other_id, other)
        if any(cp_retime._crane_flags(bay, block, other_block)):
            risk += _pair_weight(prob["blocks"][bid], prob["blocks"][other_id])
    return risk


def _source_assignments(prob: dict, solutions: list[dict]) -> list[dict[int, dict]]:
    parsed = []
    for solution in solutions:
        try:
            assignments, *_ = M._parse_solution(prob, solution)
        except (KeyError, TypeError, ValueError):
            continue
        if len(assignments) == len(prob["blocks"]):
            parsed.append(assignments)
    return parsed


def _candidate_sets(
    prob: dict,
    incumbent: dict[int, dict],
    source_solutions: list[dict],
) -> dict[int, list[tuple[int, int, int]]]:
    bays = [Bay.from_dict(data, bay_id) for bay_id, data in enumerate(prob["bays"])]
    sources = _source_assignments(prob, source_solutions)
    placed_by_bay: dict[int, list] = {bay_id: [] for bay_id in range(len(bays))}
    aabbs_by_bay: dict[int, list] = {bay_id: [] for bay_id in range(len(bays))}
    for placed_id, assignment in incumbent.items():
        bay_id = assignment["bay_id"]
        block = cp_retime._blk(prob["blocks"], placed_id, assignment)
        placed_by_bay[bay_id].append(block)
        aabbs_by_bay[bay_id].append(block.bounding_rect())

    candidates = {}
    for bid, current in incumbent.items():
        bay_id = current["bay_id"]
        keep = (int(current["x"]), int(current["y"]), int(current["orient_idx"]))
        options = {keep}
        for source in sources:
            alternate = source[bid]
            if alternate["bay_id"] == bay_id:
                options.add((
                    int(alternate["x"]), int(alternate["y"]),
                    int(alternate["orient_idx"]),
                ))
        for orient in range(len(prob["blocks"][bid]["shape"])):
            bbox = bg._block_bbox(prob["blocks"][bid], orient)
            for x, y in M._gen_candidates(
                    bays[bay_id], placed_by_bay[bay_id], aabbs_by_bay[bay_id], bbox):
                options.add((int(x), int(y), orient))
        valid = [
            key for key in options
            if bays[bay_id].contains_block(cp_retime._blk(
                prob["blocks"], bid,
                {"x": key[0], "y": key[1], "orient_idx": key[2]},
            ))
        ]
        ranked = sorted(
            (key for key in valid if key != keep),
            key=lambda key: (_position_risk(prob, bays, incumbent, bid, key), key),
        )
        candidates[bid] = [keep, *ranked[:max(0, CAP - 1)]]
    return candidates


def _horizon(prob: dict, ids: list[int], incumbent: dict[int, dict]) -> int:
    blocks = prob["blocks"]
    return (
        max(
            max(int(incumbent[bid]["exit"]) for bid in ids),
            max(int(blocks[bid]["due_date"]) for bid in ids),
        )
        + 2 * max(int(blocks[bid]["processing_time"]) for bid in ids)
    )


def _add_geometry_constraints(
    model: cp_model.CpModel,
    prob: dict,
    bay_id: int,
    ids: list[int],
    candidates: dict[int, list[tuple[int, int, int]]],
    order_rank: dict[int, int],
    start: dict[int, cp_model.IntVar],
    end: dict[int, cp_model.IntVar],
    pick: dict[tuple[int, int], cp_model.BoolVar],
) -> None:
    bay = Bay.from_dict(prob["bays"][bay_id], bay_id)
    cmp = _Cmp(model)
    for left_index, left_id in enumerate(ids):
        for right_id in ids[left_index + 1:]:
            conditions = None
            for left_option, left_key in enumerate(candidates[left_id]):
                left = cp_retime._blk(
                    prob["blocks"], left_id,
                    {"x": left_key[0], "y": left_key[1], "orient_idx": left_key[2]},
                )
                for right_option, right_key in enumerate(candidates[right_id]):
                    right = cp_retime._blk(
                        prob["blocks"], right_id,
                        {"x": right_key[0], "y": right_key[1],
                         "orient_idx": right_key[2]},
                    )
                    flags = cp_retime._crane_flags(bay, left, right)
                    literals = [pick[left_id, left_option], pick[right_id, right_option]]
                    if flags[0]:
                        if order_rank[left_id] < order_rank[right_id]:
                            model.Add(end[left_id] <= start[right_id]).OnlyEnforceIf(literals)
                        else:
                            model.Add(end[right_id] <= start[left_id]).OnlyEnforceIf(literals)
                        continue
                    if not any(flags[1:]):
                        continue
                    if conditions is None:
                        conditions = _pair_conds(
                            cmp,
                            start[left_id], end[left_id], left_id,
                            start[right_id], end[right_id], right_id,
                        )
                    for flag, key in zip(flags[1:], ("c_be", "b_ce", "c_bx", "b_cx")):
                        if flag:
                            _gate(model, literals, conditions[key])


def _solve_bay(
    prob: dict,
    bay_id: int,
    ids: list[int],
    incumbent: dict[int, dict],
    candidates: dict[int, list[tuple[int, int, int]]],
    seconds: float,
) -> dict[int, dict] | None:
    blocks = prob["blocks"]
    current_tardiness = sum(
        max(0, int(incumbent[bid]["exit"]) - int(blocks[bid]["due_date"]))
        for bid in ids
    )
    if not ids or current_tardiness == 0 or seconds < 1.0:
        return None
    horizon = _horizon(prob, ids, incumbent)
    model = cp_model.CpModel()
    start: dict[int, cp_model.IntVar] = {}
    end: dict[int, cp_model.IntVar] = {}
    tardiness: dict[int, cp_model.IntVar] = {}
    pick: dict[tuple[int, int], cp_model.BoolVar] = {}
    for bid in ids:
        block = blocks[bid]
        release = int(block["release_time"])
        proc = int(block["processing_time"])
        start[bid] = model.NewIntVar(release, horizon - proc, f"s{bid}")
        end[bid] = model.NewIntVar(release + proc, horizon, f"e{bid}")
        model.Add(end[bid] == start[bid] + proc)
        tardiness[bid] = model.NewIntVar(0, horizon, f"t{bid}")
        model.AddMaxEquality(tardiness[bid], [end[bid] - int(block["due_date"]), 0])
        choices = []
        for option_index in range(len(candidates[bid])):
            variable = model.NewBoolVar(f"p{bid}_{option_index}")
            pick[bid, option_index] = variable
            choices.append(variable)
        model.AddExactlyOne(choices)

    ordered = sorted(
        ids,
        key=lambda bid: (
            int(incumbent[bid]["entry"]), int(incumbent[bid]["exit"]), bid),
    )
    order_rank = {bid: rank for rank, bid in enumerate(ordered)}
    _add_geometry_constraints(
        model, prob, bay_id, ids, candidates, order_rank, start, end, pick)
    model.Add(sum(tardiness.values()) <= current_tardiness)
    model.Minimize(sum(tardiness.values()))
    for bid in ids:
        current = incumbent[bid]
        keep = (int(current["x"]), int(current["y"]), int(current["orient_idx"]))
        for option_index, key in enumerate(candidates[bid]):
            model.AddHint(pick[bid, option_index], int(key == keep))
        model.AddHint(start[bid], int(current["entry"]))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, seconds)
    solver.parameters.num_search_workers = WORKERS
    solver.parameters.random_seed = 1
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    result = {}
    for bid in ids:
        option_index = next(
            index for index in range(len(candidates[bid]))
            if solver.Value(pick[bid, index])
        )
        x, y, orient = candidates[bid][option_index]
        result[bid] = {
            "block_id": bid,
            "bay_id": bay_id,
            "x": x,
            "y": y,
            "orient_idx": orient,
            "entry": int(solver.Value(start[bid])),
            "exit": int(solver.Value(end[bid])),
        }
    return result


def refine(
    prob: dict,
    incumbent_solution: dict,
    source_solutions: list[dict],
    deadline: float,
) -> tuple[dict, dict]:
    """Return a checker-feasible strict improvement, or the incumbent unchanged."""
    best_solution = incumbent_solution
    best_result = M.check_feasibility(prob, best_solution)
    if not best_result["feasible"] or best_result.get("obj1", 0) <= 0:
        return best_solution, best_result
    for iteration in range(ITERATIONS):
        if time.monotonic() >= deadline - 2.0:
            break
        incumbent, *_ = M._parse_solution(prob, best_solution)
        candidates = _candidate_sets(prob, incumbent, source_solutions)
        candidate = {bid: dict(assignment) for bid, assignment in incumbent.items()}
        bay_ids = list(range(len(prob["bays"])))
        for bay_offset, bay_id in enumerate(bay_ids):
            left = deadline - time.monotonic() - 1.0
            if left < 1.0:
                break
            ids = sorted(
                bid for bid, assignment in incumbent.items()
                if assignment["bay_id"] == bay_id
            )
            result = _solve_bay(
                prob, bay_id, ids, incumbent, candidates,
                left / max(1, len(bay_ids) - bay_offset),
            )
            if result is not None:
                candidate.update(result)
        candidate_solution = {"operations": M._build_operations(candidate)}
        candidate_result = M.check_feasibility(prob, candidate_solution)
        if (candidate_result["feasible"]
                and candidate_result["objective"] < best_result["objective"]):
            print(
                f"LAYOUT {iteration + 1}: {best_result['objective']:,.0f} -> "
                f"{candidate_result['objective']:,.0f}",
                flush=True,
            )
            best_solution, best_result = candidate_solution, candidate_result
        else:
            break
    return best_solution, best_result
