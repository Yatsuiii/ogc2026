"""R2.3a candidate-cap attribution audit.

This is a diagnostic harness, not a solver change.

It shadows the production _try_place_block call and asks, at the same real search
state, whether evaluating the complete existing candidate-position set would return
a better placement-score candidate than the production top-K cap.

The harness intentionally does NOT claim a solver improvement. A lower placement
score below rank K still has to survive the caller's incremental feasibility and
global objective gates. This file only tests whether cap truncation error exists
inside the current bounding-box-contact representation.

Environment:
  SUB=archive/submissions/submission_v39
  INSTS=31,38,40
  T=45
  MAX_AUDITS=200
  MIN_FULL=17
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _load_submission(name: str):
    sub = ROOT / name
    sys.path.insert(0, str(sub))
    spec = importlib.util.spec_from_file_location("myalgorithm", sub / "myalgorithm.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {sub}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["myalgorithm"] = module
    spec.loader.exec_module(module)
    return module


def _ranked_full(module, candidates, bb, placed_aabbs):
    """Return candidates sorted by production's rank tuple, without truncation."""
    if not candidates:
        return []
    lx, ly, hx, hy = bb
    cand_aabbs = [(px + lx, py + ly, px + hx, py + hy) for (px, py) in candidates]
    counts = module._candidate_overlap_counts(cand_aabbs, placed_aabbs)
    ranked = [
        (counts[k], py + hy, px, px, py)
        for k, (px, py) in enumerate(candidates)
    ]
    ranked.sort()
    return [(r[3], r[4]) for r in ranked]


def _candidate_rank(candidate, ranked):
    for idx, item in enumerate(ranked, start=1):
        if item == candidate:
            return idx
    return None


class CandidateCapAuditor:
    def __init__(self, module, max_audits: int, min_full: int, original_try):
        self.M = module
        self.max_audits = max_audits
        self.min_full = min_full
        self.calls = 0
        self.audited_calls = 0
        self.orientations = 0
        self.truncated_orientations = 0
        self.errors = []
        self.original_try = original_try

    def install(self):
        auditor = self
        module = self.M

        def audited_try_place_block(
            bid,
            prob_info,
            bays,
            bay_placed,
            bay_schedule,
            bay_loads,
            bay_weights,
            w1,
            w2,
            w3,
            restrict_bay=None,
            return_score=False,
        ):
            auditor.calls += 1
            if auditor.audited_calls >= auditor.max_audits:
                return auditor.original_try(
                    bid, prob_info, bays, bay_placed, bay_schedule, bay_loads,
                    bay_weights, w1, w2, w3, restrict_bay, return_score)

            auditor.audited_calls += 1
            cap_score, cap_assign, full_score, full_assign = auditor.evaluate(
                bid, prob_info, bays, bay_placed, bay_schedule, bay_loads,
                bay_weights, w1, w2, w3, restrict_bay)
            if full_assign is not None and full_score < cap_score - 1e-9:
                auditor.errors.append({
                    "call": auditor.calls,
                    "block_id": bid,
                    "cap_score": cap_score,
                    "full_score": full_score,
                    "delta": cap_score - full_score,
                    "cap_assign": cap_assign,
                    "full_assign": full_assign,
                })
            if return_score:
                return cap_assign, cap_score
            return cap_assign

        module._try_place_block = audited_try_place_block

    def restore(self):
        self.M._try_place_block = self.original_try

    def evaluate(
        self,
        bid,
        prob_info,
        bays,
        bay_placed,
        bay_schedule,
        bay_loads,
        bay_weights,
        w1,
        w2,
        w3,
        restrict_bay,
    ):
        module = self.M
        blocks_data = prob_info["blocks"]
        blk_data = blocks_data[bid]
        r_time = blk_data["release_time"]
        proc = blk_data["processing_time"]
        due = blk_data["due_date"]
        workload = blk_data["workload"]
        prefs = blk_data["bay_preferences"]
        s_max = max(prefs)

        bay_indices = [restrict_bay] if restrict_bay is not None else range(len(bays))
        cap_score = float("inf")
        cap_assign = None
        full_score = float("inf")
        full_assign = None
        best_full_meta = None

        for j in bay_indices:
            bay = bays[j]
            pref_penalty = s_max - prefs[j]
            placed_aabbs_j = [b.bounding_rect() for b in bay_placed[j]]
            for oi in range(len(blk_data["shape"])):
                bb = module.bg._block_bbox(blk_data, oi)
                bw, bh = bb[2] - bb[0], bb[3] - bb[1]
                if bw > bay.width + 1e-6 or bh > bay.height + 1e-6:
                    continue

                full_candidates = module.bg._candidate_positions(
                    bay.width, bay.height, bay_placed[j], bb)
                cap_candidates = module._rank_and_cap_candidates(
                    full_candidates, bb, placed_aabbs_j,
                    module._MAX_CANDIDATES_PER_ORIENT)

                cap_score, cap_assign = module._scan_candidates(
                    cap_candidates, bid, blk_data, j, oi, bb, bay, bay_placed[j],
                    bay_schedule[j], r_time, proc, due, workload, pref_penalty,
                    bay_loads, bay_weights, w1, w2, w3, cap_score, cap_assign)

                if len(full_candidates) < self.min_full:
                    continue
                self.orientations += 1
                if len(full_candidates) > len(cap_candidates):
                    self.truncated_orientations += 1

                prior_score = full_score
                full_score, full_assign = module._scan_candidates(
                    full_candidates, bid, blk_data, j, oi, bb, bay, bay_placed[j],
                    bay_schedule[j], r_time, proc, due, workload, pref_penalty,
                    bay_loads, bay_weights, w1, w2, w3, full_score, full_assign)

                if full_assign is not None and full_score < prior_score - 1e-9:
                    ranked = _ranked_full(module, full_candidates, bb, placed_aabbs_j)
                    best_full_meta = {
                        "bay_id": j,
                        "orient_idx": oi,
                        "full_candidate_count": len(full_candidates),
                        "cap_count": len(cap_candidates),
                        "rank": _candidate_rank(
                            (full_assign["x"], full_assign["y"]), ranked),
                    }

        if full_assign is not None and best_full_meta is not None:
            full_assign = dict(full_assign)
            full_assign["_r23_meta"] = best_full_meta
        return cap_score, cap_assign, full_score, full_assign

    def summary(self):
        deltas = [item["delta"] for item in self.errors]
        below_cap = [
            item["full_assign"].get("_r23_meta", {}).get("rank")
            for item in self.errors
        ]
        below_cap = [rank for rank in below_cap if rank is not None]
        return {
            "try_place_calls": self.calls,
            "audited_calls": self.audited_calls,
            "orientations_evaluated": self.orientations,
            "truncated_orientations": self.truncated_orientations,
            "truncation_errors": len(self.errors),
            "max_score_delta": max(deltas) if deltas else 0.0,
            "mean_score_delta": (sum(deltas) / len(deltas)) if deltas else 0.0,
            "worst_rank": max(below_cap) if below_cap else None,
            "examples": self.errors[:10],
        }


def _instance_path(number: int) -> Path:
    directory = "instances" if number <= 20 else "instances2"
    return HERE / directory / f"prob_{number}.json"


def run_instance(module, original_try, inst: int, budget: float,
                 max_audits: int, min_full: int):
    from utils import Bay, check_feasibility

    prob = json.loads(_instance_path(inst).read_text())
    blocks_data = prob["blocks"]
    weights = prob["weights"]
    bay_weights = module._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    initial = module._trivial_feasible(prob)
    assignments, bay_placed, bay_schedule, bay_loads = module._parse_solution(
        prob, initial)
    r0 = check_feasibility(prob, initial)

    auditor = CandidateCapAuditor(
        module, max_audits=max_audits, min_full=min_full,
        original_try=original_try)
    auditor.install()
    start = time.monotonic()
    try:
        with redirect_stdout(StringIO()):
            sol, obj = module._reinsertion_engine(
                prob, bays, blocks_data, bay_weights,
                weights["w1"], weights["w2"], weights["w3"],
                assignments, bay_placed, bay_schedule, bay_loads,
                r0["objective"], start + budget)
            result = check_feasibility(prob, sol)
    finally:
        auditor.restore()
    return {
        "instance": inst,
        "budget": budget,
        "elapsed": time.monotonic() - start,
        "final_feasible": result.get("feasible", False),
        "final_objective": result.get("objective"),
        "final_z1": result.get("obj1"),
        "engine_reported_objective": obj,
        "audit": auditor.summary(),
    }


def main():
    sub = os.environ.get("SUB", "archive/submissions/submission_v39")
    instances = [
        int(part) for part in os.environ.get("INSTS", "31,38,40").split(",")
        if part.strip()
    ]
    budget = float(os.environ.get("T", "45"))
    max_audits = int(os.environ.get("MAX_AUDITS", "200"))
    min_full = int(os.environ.get("MIN_FULL", "17"))

    module = _load_submission(sub)
    original_try = module._try_place_block
    output = {
        "submission": sub,
        "budget": budget,
        "max_audits": max_audits,
        "min_full": min_full,
        "cap": module._MAX_CANDIDATES_PER_ORIENT,
        "instances": [],
    }
    for inst in instances:
        output["instances"].append(
            run_instance(module, original_try, inst, budget, max_audits, min_full))
    text = json.dumps(output, indent=2, sort_keys=True)
    out_path = os.environ.get("OUT")
    if out_path:
        Path(out_path).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
