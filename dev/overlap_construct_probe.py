"""Overlapping-lookahead CP construction followed by the production engine.

Unlike the closed disjoint-window constructor, each solve sees a larger active set and
commits only a small earliest-entry prefix. Uncommitted blocks are re-solved in later
windows, so a single batch cannot freeze the entire downstream basin.

Usage:
  overlap_construct_probe.py <submission_dir> <instance> <out_json>

Environment:
  OC_BUILD=120 OC_ENGINE=120 OC_WIN=24 OC_STRIDE=6 OC_CANDS=24 OC_CP_T=12
  OC_ORDER=schedule_first|edd|release
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV = os.path.join(ROOT, "dev")
sub, instance_path, output_path = sys.argv[1:4]
sys.path.insert(0, os.path.abspath(sub))
sys.path.insert(1, DEV)

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
import cpsat_construct as old_construct  # noqa: E402
import xbay_repair as X  # noqa: E402


BUILD = float(os.environ.get("OC_BUILD", "120"))
ENGINE = float(os.environ.get("OC_ENGINE", "120"))
WIN = int(os.environ.get("OC_WIN", "24"))
STRIDE = int(os.environ.get("OC_STRIDE", "6"))
CANDS = int(os.environ.get("OC_CANDS", "24"))
CP_T = float(os.environ.get("OC_CP_T", "12"))
ORDER = os.environ.get("OC_ORDER", "schedule_first")


def block_order(problem: dict) -> list[int]:
    blocks = problem["blocks"]
    if ORDER == "schedule_first":
        return M._order_schedule_first(problem)
    if ORDER == "edd":
        return sorted(range(len(blocks)),
                      key=lambda b: (blocks[b]["due_date"] - blocks[b]["processing_time"],
                                     blocks[b]["release_time"]))
    return sorted(range(len(blocks)), key=lambda b: blocks[b]["release_time"])


def partial_state(problem: dict, placed: dict):
    n_bays = len(problem["bays"])
    if not placed:
        return {}, [[] for _ in range(n_bays)], [[] for _ in range(n_bays)], [0.0] * n_bays
    solution = {"operations": M._build_operations(placed)}
    return M._parse_solution(problem, solution)


def greedy_commit(problem: dict, placed: dict, bid: int, bays, bay_weights,
                  w1: float, w2: float, w3: float) -> None:
    assignments, bay_placed, bay_schedule, bay_loads = partial_state(problem, placed)
    candidate = M._try_place_block(
        bid, problem, bays, bay_placed, bay_schedule, bay_loads,
        bay_weights, w1, w2, w3,
    )
    if (candidate is not None
            and M._incr_feasible_insert(problem, bays, assignments, bid, candidate)):
        placed[bid] = candidate
        return

    # Defensive total fallback: one block after every committed operation.
    cursor = max((a["exit"] for a in placed.values()), default=0)
    blocks_data = problem["blocks"]
    for bay_id, bay in enumerate(bays):
        fit = old_construct._fits(blocks_data, bid, bay)
        if fit is None:
            continue
        orient, x, y = fit
        entry = max(blocks_data[bid]["release_time"], cursor)
        placed[bid] = {
            "block_id": bid, "bay_id": bay_id, "x": x, "y": y,
            "orient_idx": orient, "entry": entry,
            "exit": entry + blocks_data[bid]["processing_time"],
        }
        return
    raise RuntimeError(f"block {bid} fits no bay")


def construct(problem: dict) -> tuple[dict, dict]:
    blocks = problem["blocks"]
    bays = [M.Bay.from_dict(data, index)
            for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    w1, w2, w3 = (problem["weights"][key] for key in ("w1", "w2", "w3"))
    remaining = block_order(problem)
    placed: dict[int, dict] = {}
    deadline = time.monotonic() + BUILD
    horizon = (max(block["due_date"] for block in blocks)
               + sum(block["processing_time"] for block in blocks))
    stats = {"solves": 0, "fallbacks": 0, "committed": 0}

    while remaining:
        active = remaining[:min(WIN, len(remaining))]
        frozen = old_construct._frozen_from_placed(placed, blocks, bays)
        solved = None
        if deadline - time.monotonic() > 1.0:
            candidates = {
                bid: old_construct._construct_candidates(
                    blocks, bid, bays, frozen, CANDS)
                for bid in active
            }
            if all(candidates[bid] for bid in active):
                solved = X._solve_window_xbay(
                    problem, blocks, bays, active, frozen, candidates, horizon,
                    min(CP_T, max(0.1, deadline - time.monotonic())),
                )

        if solved is None or len(solved) != len(active):
            commit_ids = active[:1]
            for bid in commit_ids:
                greedy_commit(problem, placed, bid, bays, bay_weights, w1, w2, w3)
            stats["fallbacks"] += 1
        else:
            count = min(max(1, STRIDE), len(active))
            commit_ids = sorted(
                active,
                key=lambda bid: (solved[bid][4], blocks[bid]["due_date"], bid),
            )[:count]
            for bid in commit_ids:
                bay_id, x, y, orient, entry, exit_time = solved[bid]
                placed[bid] = {
                    "block_id": bid, "bay_id": bay_id, "x": x, "y": y,
                    "orient_idx": orient, "entry": entry, "exit": exit_time,
                }
            stats["solves"] += 1

        committed = set(commit_ids)
        remaining = [bid for bid in remaining if bid not in committed]
        stats["committed"] += len(commit_ids)
        if stats["committed"] % 30 == 0 or not remaining:
            print(
                f"  construct committed={stats['committed']}/{len(blocks)} "
                f"solves={stats['solves']} fallback={stats['fallbacks']} "
                f"remain={max(0.0, deadline - time.monotonic()):.1f}s",
                flush=True,
            )

    return {"operations": M._build_operations(placed)}, stats


def settle(problem: dict, solution: dict) -> tuple[dict, dict]:
    initial = M.check_feasibility(problem, solution)
    if not initial["feasible"]:
        return solution, initial
    blocks = problem["blocks"]
    bays = [M.Bay.from_dict(data, index)
            for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    w1, w2, w3 = (problem["weights"][key] for key in ("w1", "w2", "w3"))
    state = M._parse_solution(problem, solution)
    with contextlib.redirect_stdout(io.StringIO()):
        improved, _ = M._reinsertion_engine(
            problem, bays, blocks, bay_weights, w1, w2, w3,
            *state, initial["objective"], time.monotonic() + ENGINE,
        )
    return improved, M.check_feasibility(problem, improved)


def result_line(tag: str, result: dict) -> str:
    if not result["feasible"]:
        return f"{tag}: INFEASIBLE stage={result.get('stage')}"
    return (f"{tag}: obj={result['objective']:,.0f} Z1={result['obj1']:.0f} "
            f"Z2={result['obj2']:.0f} Z3={result['obj3']:.0f}")


with open(instance_path, encoding="utf-8") as handle:
    problem = json.load(handle)

started = time.monotonic()
raw_solution, construction_stats = construct(problem)
raw_result = M.check_feasibility(problem, raw_solution)
print(result_line("raw", raw_result), flush=True)
final_solution, final_result = settle(problem, raw_solution)
print(result_line("settled", final_result), flush=True)
print(
    f"elapsed={time.monotonic() - started:.1f}s order={ORDER} win={WIN} "
    f"stride={STRIDE} cands={CANDS} cp_t={CP_T} stats={construction_stats}",
    flush=True,
)

with open(output_path, "w", encoding="utf-8") as handle:
    json.dump(final_solution, handle, separators=(",", ":"))
