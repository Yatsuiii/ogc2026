#!/usr/bin/env python3
"""R2.2c equal-time A/B for online tied-operation order recovery."""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import itertools
import json
import math
import os
import sys
import time


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["OGC_RESTARTS"] = "0"
os.environ["OGC_MAX_OUTER"] = "0"
os.environ["OGC_SLICE_PASSES"] = "8"
os.environ["OGC_PLATEAU"] = "0"
os.environ["PYTHONHASHSEED"] = "0"
sys.path.insert(0, os.path.join(ROOT, "dev"))
sys.path.insert(0, os.path.join(ROOT, "archive/submissions/submission_v39"))

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402

import timing_domain_oracle as O  # noqa: E402
import r22_order_oracle as R22  # noqa: E402
from r22b_order_state import OrderedSerializer  # noqa: E402


class OnlineOrderRecovery:
    def __init__(self, serializer: OrderedSerializer, max_orders: int):
        self.serializer = serializer
        self.max_orders = max_orders
        self.original_sweep = M._reinsertion_sweep
        self.stats = {
            "incremental_rejections": 0,
            "tied_rejections": 0,
            "order_enumerations": 0,
            "order_cap_hits": 0,
            "order_recoveries": 0,
            "accepted_recoveries": 0,
            "orders_checked": 0,
            "enumeration_timeouts": 0,
        }

    def _recover(
        self, problem, bays, assignments, block_id, candidate, engine_deadline
    ):
        self.stats["incremental_rejections"] += 1
        same_bay_ties = {
            int(value)
            for other_id, assignment in assignments.items()
            if assignment["bay_id"] == candidate["bay_id"]
            for value in (assignment["entry"], assignment["exit"])
        }
        tied_values = [
            value
            for value in (candidate["entry"], candidate["exit"])
            if int(value) in same_bay_ties
        ]
        if not tied_values:
            return None
        self.stats["tied_rejections"] += 1
        trial = dict(assignments)
        trial[block_id] = dict(candidate)
        candidate_solution = {
            "operations": self.serializer.build(trial)
        }
        affected = [
            str(int(value))
            for value in dict.fromkeys(tied_values)
            if len(candidate_solution["operations"].get(str(int(value)), [])) > 1
        ]
        default = M.check_feasibility(problem, candidate_solution)
        if default.get("feasible") or default.get("stage") != 5 or not affected:
            return None
        self.stats["order_enumerations"] += 1
        variants = []
        total = 1
        for time_key in affected:
            operations = candidate_solution["operations"][time_key]
            exits = [op for op in operations if op["type"] == "EXIT"]
            entries = [op for op in operations if op["type"] == "ENTRY"]
            total *= math.factorial(len(exits)) * math.factorial(len(entries))
            if total > self.max_orders:
                self.stats["order_cap_hits"] += 1
                return None
            variants.append(
                (
                    time_key,
                    [
                        list(exit_order) + list(entry_order)
                        for exit_order in itertools.permutations(exits)
                        for entry_order in itertools.permutations(entries)
                    ],
                )
            )
        recovered = None
        recovered_solution = None
        checked = 0
        local_deadline = min(engine_deadline, time.monotonic() + 1.0)
        for choices in itertools.product(*(values for _, values in variants)):
            if time.monotonic() >= local_deadline:
                self.stats["enumeration_timeouts"] += 1
                break
            trial_solution = copy.deepcopy(candidate_solution)
            for (time_key, _values), operations in zip(variants, choices):
                trial_solution["operations"][time_key] = operations
            checked += 1
            result = M.check_feasibility(problem, trial_solution)
            if result.get("feasible"):
                recovered = result
                recovered_solution = trial_solution
                break
        self.stats["orders_checked"] += checked
        if recovered is None:
            return None
        self.stats["order_recoveries"] += 1
        return {
            time_key: recovered_solution["operations"][time_key]
            for time_key in affected
        }

    def sweep(
        self,
        prob_info,
        bays,
        blocks_data,
        bay_weights,
        w1,
        w2,
        w3,
        assignments,
        bay_placed,
        bay_schedule,
        bay_loads,
        best_obj,
        deadline,
        sweep_break=True,
        max_passes=200,
    ):
        total_acc = 0
        for _pass in range(max_passes):
            if time.monotonic() >= deadline:
                break
            priority = sorted(
                assignments.items(),
                key=lambda item: -(
                    w1
                    * max(
                        0,
                        item[1]["exit"]
                        - blocks_data[item[0]]["due_date"],
                    )
                    + w3
                    * (
                        max(blocks_data[item[0]]["bay_preferences"])
                        - blocks_data[item[0]]["bay_preferences"][
                            item[1]["bay_id"]
                        ]
                    )
                ),
            )
            round_acc = 0
            for block_id, assignment in priority:
                if time.monotonic() >= deadline:
                    break
                contribution = (
                    w1
                    * max(
                        0,
                        assignment["exit"]
                        - blocks_data[block_id]["due_date"],
                    )
                    + w3
                    * (
                        max(blocks_data[block_id]["bay_preferences"])
                        - blocks_data[block_id]["bay_preferences"][
                            assignment["bay_id"]
                        ]
                    )
                )
                if contribution <= 1e-9 and sweep_break:
                    break
                old = M._remove_block(
                    block_id,
                    assignments,
                    bay_placed,
                    bay_schedule,
                    bay_loads,
                    blocks_data,
                )
                new = M._try_place_block(
                    block_id,
                    prob_info,
                    bays,
                    bay_placed,
                    bay_schedule,
                    bay_loads,
                    bay_weights,
                    w1,
                    w2,
                    w3,
                )
                pending_overrides = None
                if new is not None and not M._incr_feasible_insert(
                    prob_info, bays, assignments, block_id, new
                ):
                    pending_overrides = self._recover(
                        prob_info,
                        bays,
                        assignments,
                        block_id,
                        new,
                        deadline,
                    )
                    if pending_overrides is None:
                        new = None
                if new is None:
                    M._insert_block(
                        old,
                        bay_placed,
                        bay_schedule,
                        bay_loads,
                        blocks_data,
                        assignments,
                    )
                    continue
                M._insert_block(
                    new,
                    bay_placed,
                    bay_schedule,
                    bay_loads,
                    blocks_data,
                    assignments,
                )
                new_objective = M._compute_objective_approx(
                    prob_info, assignments, bay_loads, bay_weights
                )
                if new_objective < best_obj - 1e-6:
                    best_obj = new_objective
                    round_acc += 1
                    if pending_overrides is not None:
                        for time_key, operations in pending_overrides.items():
                            self.serializer.order_keys[time_key] = [
                                (operation["type"], operation["block_id"])
                                for operation in operations
                            ]
                        self.stats["accepted_recoveries"] += 1
                else:
                    M._remove_block(
                        block_id,
                        assignments,
                        bay_placed,
                        bay_schedule,
                        bay_loads,
                        blocks_data,
                    )
                    M._insert_block(
                        old,
                        bay_placed,
                        bay_schedule,
                        bay_loads,
                        blocks_data,
                        assignments,
                    )
            total_acc += round_acc
            if round_acc == 0:
                break
        return best_obj, total_acc

    def install(self):
        M._reinsertion_sweep = self.sweep
        M._build_operations = self.serializer.build

    def uninstall(self):
        M._reinsertion_sweep = self.original_sweep
        M._build_operations = self.serializer.original


def _engine(problem, solution, seconds, online=False, max_orders=100000):
    M._base_packs.clear()
    M._blk_memo.clear()
    bays = [M.Bay.from_dict(data, index) for index, data in enumerate(problem["bays"])]
    bay_weights = M._bay_weights(problem["bays"])
    weights = problem["weights"]
    assignments, placed, schedule, loads = M._parse_solution(
        problem, copy.deepcopy(solution)
    )
    before = M.check_feasibility(problem, solution)
    recovery = None
    if online:
        serializer = OrderedSerializer({})
        recovery = OnlineOrderRecovery(serializer, max_orders)
        recovery.install()
    started = time.monotonic()
    try:
        candidate, _approx = M._reinsertion_engine(
            problem,
            bays,
            problem["blocks"],
            bay_weights,
            weights["w1"],
            weights["w2"],
            weights["w3"],
            assignments,
            placed,
            schedule,
            loads,
            before["objective"],
            started + seconds,
        )
    finally:
        if recovery is not None:
            recovery.uninstall()
    return {
        "before": before,
        "after": M.check_feasibility(problem, candidate),
        "seconds": time.monotonic() - started,
        "stats": recovery.stats if recovery is not None else {},
    }


def _instance(number, base_budget, engine_seconds, max_orders):
    problem = O._load(number)
    solution, capture, capture_seconds = O._baseline(problem, base_budget)
    if not capture.get("feasible"):
        return {
            "instance": f"prob_{number}",
            "status": "infeasible_capture",
            "capture": capture,
        }
    # Freeze a canonical state shared by both arms.
    assignments = M._parse_solution(problem, solution)[0]
    solution = {"operations": M._build_operations(assignments)}
    control = _engine(problem, solution, engine_seconds, False, max_orders)
    challenger = _engine(problem, solution, engine_seconds, True, max_orders)
    return {
        "instance": f"prob_{number}",
        "status": "ok",
        "capture_seconds": capture_seconds,
        "control": control,
        "challenger": challenger,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--instances", default="31,38,40")
    parser.add_argument("--base-budget", type=float, default=60.0)
    parser.add_argument("--engine-seconds", type=float, default=60.0)
    parser.add_argument("--max-orders", type=int, default=1000)
    args = parser.parse_args()
    rows = [
        _instance(
            int(value),
            args.base_budget,
            args.engine_seconds,
            args.max_orders,
        )
        for value in args.instances.split(",")
    ]
    valid = all(
        row["status"] == "ok"
        and row["control"]["after"].get("feasible")
        and row["challenger"]["after"].get("feasible")
        for row in rows
    )
    wins = losses = ties = material_regressions = accepted = 0
    if valid:
        for row in rows:
            control = row["control"]["after"]["objective"]
            challenger = row["challenger"]["after"]["objective"]
            accepted += row["challenger"]["stats"]["accepted_recoveries"]
            if challenger < control - 1e-6:
                wins += 1
            elif control < challenger - 1e-6:
                losses += 1
                if challenger > 1.01 * control:
                    material_regressions += 1
            else:
                ties += 1
    result = {
        "hypothesis": (
            "online tied-order recovery improves equal-time engine outcomes"
        ),
        "instances": rows,
        "engine_seconds": args.engine_seconds,
        "execution_valid": valid,
        "accepted_recoveries": accepted,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "material_regressions": material_regressions,
        "kill_gate_pass": (
            valid
            and accepted > 0
            and wins >= 2
            and material_regressions == 0
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
    print(
        json.dumps(
            {
                "execution_valid": valid,
                "accepted_recoveries": accepted,
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "material_regressions": material_regressions,
                "kill_gate_pass": result["kill_gate_pass"],
                "output": args.output,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
