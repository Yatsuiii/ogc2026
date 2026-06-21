"""Experiment: can an EDD start built from myalgorithm's own conservative
placement machinery recover the old-baseline basin on the regressed instances?

Constructs a from-scratch start (blocks in EDD order, _try_place_block gated by
_incr_feasible_insert), then runs the engine from it. No myalgorithm changes.
"""
import json
import os
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "submission"))

import myalgorithm as ma
import utils


def edd_start(prob_info, bays, blocks_data, bay_weights, w1, w2, w3):
    n_bays = len(bays)
    assignments = {}
    bay_placed = [[] for _ in range(n_bays)]
    bay_schedule = [[] for _ in range(n_bays)]
    bay_loads = [0.0] * n_bays
    order = sorted(range(len(blocks_data)),
                   key=lambda i: (blocks_data[i]["due_date"],
                                  blocks_data[i]["release_time"]))
    forced = 0
    for bid in order:
        new = ma._try_place_block(bid, prob_info, bays, bay_placed,
                                  bay_schedule, bay_loads, bay_weights,
                                  w1, w2, w3)
        if new is None or not ma._incr_feasible_insert(prob_info, bays,
                                                       assignments, bid, new):
            new = ma._force_place_assign(bid, prob_info, bays, bay_schedule)
            forced += 1
        ma._insert_block(new, bay_placed, bay_schedule, bay_loads,
                         blocks_data, assignments)
    return assignments, bay_placed, bay_schedule, bay_loads, forced


def main():
    for name, v5, target in [("prob_12", 257837, 120225), ("prob_2", 12510, 5480)]:
        prob = json.load(open(os.path.join(HERE, "instances", f"{name}.json")))
        bays = [utils.Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
        blocks_data = prob["blocks"]
        w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
        bay_weights = ma._bay_weights(prob["bays"])

        t0 = time.monotonic()
        assignments, bay_placed, bay_schedule, bay_loads, forced = edd_start(
            prob, bays, blocks_data, bay_weights, w1, w2, w3)
        t_con = time.monotonic() - t0

        sol = {"operations": ma._build_operations(assignments)}
        with redirect_stdout(StringIO()):
            r = utils.check_feasibility(prob, sol)
        print(f"{name}: EDD start built in {t_con:.1f}s forced={forced} "
              f"feasible={r['feasible']} obj={r.get('objective'):,.0f}", flush=True)
        if not r["feasible"]:
            ma._repair_to_feasible(prob, bays, blocks_data, bay_weights,
                                   w1, w2, w3, assignments, bay_placed,
                                   bay_schedule, bay_loads,
                                   time.monotonic() + 30)
            sol = {"operations": ma._build_operations(assignments)}
            with redirect_stdout(StringIO()):
                r = utils.check_feasibility(prob, sol)
            print(f"{name}: after repair feasible={r['feasible']} "
                  f"obj={r.get('objective'):,.0f}", flush=True)
            if not r["feasible"]:
                continue

        deadline = time.monotonic() + 100.0
        with redirect_stdout(StringIO()):
            cand_sol, cand_obj = ma._reinsertion_engine(
                prob, bays, blocks_data, bay_weights, w1, w2, w3,
                assignments, bay_placed, bay_schedule, bay_loads,
                r["objective"], deadline)
            rc = utils.check_feasibility(prob, cand_sol)
        print(f"{name}: engine(100s) from EDD start -> feasible={rc['feasible']} "
              f"obj={rc.get('objective'):,.0f}  (v5={v5:,} target={target:,})",
              flush=True)
        time.sleep(40)
    print("EXP DONE", flush=True)


if __name__ == "__main__":
    main()
