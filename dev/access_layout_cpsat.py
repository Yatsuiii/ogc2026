"""Joint position-and-time recombination for the p26 access-constructor basin.

The access beam commits one placement and entry time at a time.  This probe removes that
ordering restriction without inventing an approximate geometry model: each block keeps its
bay from a checker-feasible incumbent, chooses among positions produced by independent
access-constructor runs, and is scheduled jointly by the exact rich_cpsat geometry gates.

Usage:
    python dev/access_layout_cpsat.py INSTANCE INCUMBENT SECONDS OUTPUT

Environment:
    ALC_CAP=3       incumbent plus at most CAP-1 alternate positions per block
    ALC_BUILD=120   exact geometry-precompute budget
    ALC_WORKERS=8   CP-SAT workers
    ALC_SOURCES='dev/access_graph_beam_prob26*.json'
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
SUBMISSION = ROOT / "archive/submissions/submission_v95_dense_split15"
sys.path.insert(0, str(SUBMISSION))

import cp_retime  # noqa: E402
import myalgorithm as M  # noqa: E402
import rich_cpsat  # noqa: E402
from cpsat_repair import _pair_conds  # noqa: E402
from utils import Bay  # noqa: E402

# rich_cpsat.py has a dormant missing import; keep the correction local to this probe.
rich_cpsat._pair_conds = _pair_conds


CAP = max(1, int(os.environ.get("ALC_CAP", "3")))
BUILD_SECONDS = float(os.environ.get("ALC_BUILD", "120"))
WORKERS = max(1, int(os.environ.get("ALC_WORKERS", "8")))
PER_BAY = os.environ.get("ALC_PER_BAY", "1") == "1"
NOVEL_POSITIONS = os.environ.get("ALC_NOVEL", "0") == "1"
SOURCE_GLOB = os.environ.get(
    "ALC_SOURCES", str(ROOT / "dev/access_graph_beam_prob26*.json"))


def _load_assignments(prob: dict, path: str | Path) -> dict[int, dict] | None:
    try:
        with open(path, encoding="utf-8") as handle:
            solution = json.load(handle)
        assignments, *_ = M._parse_solution(prob, solution)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return assignments if len(assignments) == len(prob["blocks"]) else None


def _pair_weight(first: dict, second: dict) -> int:
    """Urgency overlap for ranking candidates before the exact joint solve."""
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
    """Exact conflict risk against the incumbent layout, used only to trim options."""
    assignment = incumbent[bid]
    bay_id = assignment["bay_id"]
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


def _candidate_sets(
    prob: dict,
    incumbent: dict[int, dict],
    source_paths: list[str],
) -> tuple[dict[int, dict[int, list[tuple[int, int, int]]]], list[int]]:
    bays = [Bay.from_dict(data, bay_id) for bay_id, data in enumerate(prob["bays"])]
    sources = []
    for path in source_paths:
        assignments = _load_assignments(prob, path)
        if assignments is not None:
            sources.append(assignments)

    bay_count = len(bays)
    incumbent_blocks = {bay_id: [] for bay_id in range(bay_count)}
    incumbent_aabbs = {bay_id: [] for bay_id in range(bay_count)}
    for placed_id, assignment in incumbent.items():
        bay_id = assignment["bay_id"]
        placed = cp_retime._blk(prob["blocks"], placed_id, assignment)
        incumbent_blocks[bay_id].append(placed)
        incumbent_aabbs[bay_id].append(placed.bounding_rect())
    candidates = {
        bid: {bay_id: [] for bay_id in range(bay_count)}
        for bid in incumbent
    }
    option_counts = []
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
        if NOVEL_POSITIONS:
            for orient in range(len(prob["blocks"][bid]["shape"])):
                bbox = M.bg._block_bbox(prob["blocks"][bid], orient)
                for x, y in M._gen_candidates(
                        bays[bay_id], incumbent_blocks[bay_id],
                        incumbent_aabbs[bay_id], bbox):
                    options.add((int(x), int(y), orient))
        valid = [
            key for key in options
            if bays[bay_id].contains_block(
                cp_retime._blk(
                    prob["blocks"], bid,
                    {"x": key[0], "y": key[1], "orient_idx": key[2]},
                )
            )
        ]
        ranked = sorted(
            (key for key in valid if key != keep),
            key=lambda key: (_position_risk(prob, bays, incumbent, bid, key), key),
        )
        selected = [keep, *ranked[: max(0, CAP - 1)]]
        candidates[bid][bay_id] = selected
        option_counts.append(len(selected))
    return candidates, option_counts


def _solve_per_bay(
    prob: dict,
    incumbent: dict[int, dict],
    candidates: dict[int, dict[int, list[tuple[int, int, int]]]],
    seconds: float,
) -> dict[int, dict]:
    """Solve the fixed-partition model as independent exact per-bay components."""
    result = {bid: dict(assignment) for bid, assignment in incumbent.items()}
    bay_count = len(prob["bays"])
    for bay_id in range(bay_count):
        original_ids = sorted(
            bid for bid, assignment in incumbent.items()
            if assignment["bay_id"] == bay_id
        )
        old_of_new = dict(enumerate(original_ids))
        new_of_old = {old: new for new, old in old_of_new.items()}
        local_prob = {
            "bays": [prob["bays"][bay_id]],
            "blocks": [prob["blocks"][old] for old in original_ids],
            "weights": {"w1": int(prob["weights"]["w1"]), "w2": 0, "w3": 0},
        }
        local_hint = {}
        local_candidates = {}
        current_tardiness = 0
        for old in original_ids:
            new = new_of_old[old]
            assignment = dict(incumbent[old])
            assignment["block_id"] = new
            assignment["bay_id"] = 0
            local_hint[new] = assignment
            local_candidates[new] = {0: list(candidates[old][bay_id])}
            block = prob["blocks"][old]
            current_tardiness += max(0, assignment["exit"] - block["due_date"])

        bay_started = time.monotonic()
        local_best, status, bound = rich_cpsat.solve_rich(
            local_prob,
            local_candidates,
            hint=local_hint,
            cpsat_t=max(1.0, seconds / bay_count),
            build_t=BUILD_SECONDS,
            workers=WORKERS,
            ub=int(prob["weights"]["w1"]) * current_tardiness,
            tard_budget=60,
            log=os.environ.get("ALC_LOG", "0") == "1",
        )
        print(
            f"bay={bay_id} n={len(original_ids)} current_z1={current_tardiness} "
            f"status={status} bound={bound} elapsed={time.monotonic() - bay_started:.1f}s",
            flush=True,
        )
        if local_best is None:
            continue
        for new, assignment in local_best.items():
            old = old_of_new[new]
            mapped = dict(assignment)
            mapped["block_id"] = old
            mapped["bay_id"] = bay_id
            result[old] = mapped
    return result


def main() -> None:
    if len(sys.argv) != 5:
        raise SystemExit(
            "usage: access_layout_cpsat.py INSTANCE INCUMBENT SECONDS OUTPUT")
    instance_path, incumbent_path, seconds_text, output_path = sys.argv[1:]
    seconds = float(seconds_text)
    with open(instance_path, encoding="utf-8") as handle:
        prob = json.load(handle)
    incumbent = _load_assignments(prob, incumbent_path)
    if incumbent is None:
        raise RuntimeError("incumbent could not be parsed")
    incumbent_solution = {"operations": M._build_operations(incumbent)}
    incumbent_result = M.check_feasibility(prob, incumbent_solution)
    if not incumbent_result["feasible"]:
        raise RuntimeError(f"incumbent is infeasible: {incumbent_result}")

    source_paths = sorted(glob.glob(SOURCE_GLOB))
    for extra in (ROOT / "dev/v92/sol_v95_p26_300.json",
                  ROOT / "dev/sol_prob26_box3d.json"):
        if extra.exists():
            source_paths.append(str(extra))
    started = time.monotonic()
    candidates, counts = _candidate_sets(prob, incumbent, source_paths)
    print(
        f"candidates sources={len(source_paths)} cap={CAP} "
        f"min/avg/max={min(counts)}/{sum(counts) / len(counts):.2f}/{max(counts)} "
        f"built={time.monotonic() - started:.2f}s",
        flush=True,
    )

    if PER_BAY:
        best = _solve_per_bay(prob, incumbent, candidates, seconds)
        status, bound = "per-bay", None
    else:
        best, status, bound = rich_cpsat.solve_rich(
            prob,
            candidates,
            hint=incumbent,
            cpsat_t=seconds,
            build_t=BUILD_SECONDS,
            workers=WORKERS,
            ub=incumbent_result["objective"],
            tard_budget=max(60, int(incumbent_result["obj1"])),
            log=os.environ.get("ALC_LOG", "0") == "1",
        )
        print(
            f"solve status={status} bound={bound} elapsed={time.monotonic() - started:.1f}s",
            flush=True,
        )
    best_solution, best_result = incumbent_solution, incumbent_result
    if best is not None:
        candidate_solution = {"operations": M._build_operations(best)}
        candidate_result = M.check_feasibility(prob, candidate_solution)
        print(f"checker {candidate_result}", flush=True)
        if (candidate_result["feasible"]
                and candidate_result["objective"] < incumbent_result["objective"]):
            best_solution, best_result = candidate_solution, candidate_result

    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(best_solution, handle, separators=(",", ":"))
    print(
        f"FINAL {incumbent_result['objective']:.0f}->{best_result['objective']:.0f} "
        f"delta={best_result['objective'] - incumbent_result['objective']:+.0f}",
        flush=True,
    )


if __name__ == "__main__":
    main()
