"""R2.3b candidate-cap replacement replay.

Dev-only experiment. It tests whether the below-cap placements found by R2.3a
survive the existing engine gates when returned by _try_place_block.

This is not a production implementation. It deliberately changes only one search
primitive in the challenger: for the first bounded number of placement calls where
the complete candidate set scores strictly better than cap-16, return the complete
set's best candidate. The caller's normal _incr_feasible_insert and strict
approx-objective gates still decide whether the move is kept.

Environment:
  SUB=archive/submissions/submission_v39
  INSTS=31,38,40
  T=120
  MAX_REPLACEMENTS=20
  MIN_DELTA=1e-6

Use fixed-work engine settings outside this script, e.g.:
  OGC_MAX_OUTER=2 OGC_SLICE_PASSES=2 OGC_PLATEAU=0 OGC_RESTARTS=0
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from r23_candidate_cap_audit import CandidateCapAuditor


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


def _instance_path(number: int) -> Path:
    directory = "instances" if number <= 20 else "instances2"
    return HERE / directory / f"prob_{number}.json"


class ReplayWrapper:
    def __init__(self, module, original_try, max_replacements: int,
                 min_delta: float):
        self.M = module
        self.original_try = original_try
        self.max_replacements = max_replacements
        self.min_delta = min_delta
        self.calls = 0
        self.opportunities = 0
        self.replacements = 0
        self.examples = []
        self.auditor = CandidateCapAuditor(
            module, max_audits=10**12, min_full=17, original_try=original_try)

    def install(self):
        wrapper = self
        module = self.M

        def replay_try_place_block(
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
            wrapper.calls += 1
            cap_score, cap_assign, full_score, full_assign = wrapper.auditor.evaluate(
                bid, prob_info, bays, bay_placed, bay_schedule, bay_loads,
                bay_weights, w1, w2, w3, restrict_bay)
            use_full = (
                full_assign is not None
                and full_score < cap_score - wrapper.min_delta
            )
            if use_full:
                wrapper.opportunities += 1
            if use_full and wrapper.replacements < wrapper.max_replacements:
                wrapper.replacements += 1
                returned = dict(full_assign)
                returned.pop("_r23_meta", None)
                if len(wrapper.examples) < 10:
                    wrapper.examples.append({
                        "call": wrapper.calls,
                        "block_id": bid,
                        "cap_score": cap_score,
                        "full_score": full_score,
                        "delta": cap_score - full_score,
                        "full_meta": full_assign.get("_r23_meta", {}),
                    })
                if return_score:
                    return returned, full_score
                return returned
            if return_score:
                return cap_assign, cap_score
            return cap_assign

        module._try_place_block = replay_try_place_block

    def restore(self):
        self.M._try_place_block = self.original_try

    def summary(self):
        return {
            "try_place_calls": self.calls,
            "opportunities": self.opportunities,
            "replacements_returned": self.replacements,
            "examples": self.examples,
        }


def run_engine(module, inst: int, budget: float, replay: bool,
               max_replacements: int, min_delta: float):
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

    wrapper = None
    if replay:
        wrapper = ReplayWrapper(
            module, module._try_place_block, max_replacements, min_delta)
        wrapper.install()

    start = time.monotonic()
    try:
        with redirect_stdout(StringIO()):
            sol, reported = module._reinsertion_engine(
                prob, bays, blocks_data, bay_weights,
                weights["w1"], weights["w2"], weights["w3"],
                assignments, bay_placed, bay_schedule, bay_loads,
                r0["objective"], start + budget)
            result = check_feasibility(prob, sol)
    finally:
        if wrapper is not None:
            wrapper.restore()

    return {
        "instance": inst,
        "replay": replay,
        "elapsed": time.monotonic() - start,
        "reported_objective": reported,
        "feasible": result.get("feasible", False),
        "objective": result.get("objective"),
        "z1": result.get("obj1"),
        "wrapper": wrapper.summary() if wrapper is not None else None,
    }


def main():
    sub = os.environ.get("SUB", "archive/submissions/submission_v39")
    mode = os.environ.get("MODE", "challenger")
    if mode not in {"control", "challenger"}:
        raise SystemExit("MODE must be control or challenger")
    instances = [
        int(part) for part in os.environ.get("INSTS", "31,38,40").split(",")
        if part.strip()
    ]
    budget = float(os.environ.get("T", "120"))
    max_replacements = int(os.environ.get("MAX_REPLACEMENTS", "20"))
    min_delta = float(os.environ.get("MIN_DELTA", "1e-6"))

    output = {
        "submission": sub,
        "mode": mode,
        "budget": budget,
        "max_replacements": max_replacements,
        "min_delta": min_delta,
        "instances": [],
    }
    module = _load_submission(sub)
    for inst in instances:
        output["instances"].append(run_engine(
            module, inst, budget, mode == "challenger",
            max_replacements, min_delta))

    text = json.dumps(output, indent=2, sort_keys=True)
    out_path = os.environ.get("OUT")
    if out_path:
        Path(out_path).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
