"""
Ground-truth solver runner. Produces, per instance:
  * the solution (operations dict) as JSON
  * per-block: bay, entry, exit, tardiness, on-time flag
  * objective breakdown (Z1/Z2/Z3)

Two engines:
  baseline -- ogc2026/baseline/baseline_greedy.greedyalgorithm  (constructor only)
  current  -- archive/submissions/submission_v26/myalgorithm.algorithm              (full pipeline)

Usage:
  python run_solver.py baseline <timelimit> prob_1 prob_2 ...
  python run_solver.py current  <timelimit> prob_21 ...
  (no instances => all 40)
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import time

from ogc_lib import ROOT, all_instance_names, load

OUT = os.path.join(os.path.dirname(__file__), "solver_logs")
os.makedirs(OUT, exist_ok=True)

BASELINE_DIR = os.path.join(ROOT, "ogc2026", "baseline")
CURRENT_DIR = os.path.join(ROOT, "archive/submissions/submission_v26")


def _load_module(path, name, extra_syspath):
    for p in extra_syspath:
        if p not in sys.path:
            sys.path.insert(0, p)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def get_runner(engine):
    if engine == "baseline":
        mod = _load_module(os.path.join(BASELINE_DIR, "baseline_greedy.py"),
                           "baseline_greedy", [BASELINE_DIR])
        return lambda prob, tl: mod.greedyalgorithm(prob, tl)
    elif engine == "current":
        mod = _load_module(os.path.join(CURRENT_DIR, "myalgorithm.py"),
                           "myalgorithm", [CURRENT_DIR])
        return lambda prob, tl: mod.algorithm(prob, tl)
    raise ValueError(engine)


def per_block_tardiness(prob, sol):
    """Extract per-block (bay, entry, exit, tardiness) from a solution."""
    ent = {}
    ext = {}
    for t_str, ops in sol["operations"].items():
        t = int(t_str)
        for op in ops:
            if op["type"] == "ENTRY":
                ent[op["block_id"]] = (t, op["bay_id"])
            else:
                ext[op["block_id"]] = t
    out = []
    for bid, blk in enumerate(prob["blocks"]):
        e, bay = ent.get(bid, (None, None))
        x = ext.get(bid)
        tard = max(0, x - blk["due_date"]) if x is not None else None
        out.append({"block_id": bid, "bay": bay, "entry": e, "exit": x,
                    "tardiness": tard, "due": blk["due_date"],
                    "release": blk["release_time"], "proc": blk["processing_time"]})
    return out


def main():
    engine = sys.argv[1]
    tl = float(sys.argv[2])
    names = sys.argv[3:] or all_instance_names()
    runner = get_runner(engine)
    # utils for feasibility from whichever dir
    sys.path.insert(0, BASELINE_DIR if engine == "baseline" else CURRENT_DIR)
    from utils import check_feasibility

    summary = []
    for name in names:
        prob = load(name)
        t0 = time.time()
        with contextlib.redirect_stdout(io.StringIO()):
            sol = runner(prob, tl)
        dt = time.time() - t0
        res = check_feasibility(prob, sol)
        pbt = per_block_tardiness(prob, sol)
        tag = f"{engine}_{name}"
        with open(os.path.join(OUT, f"{tag}.json"), "w") as f:
            json.dump({"feasible": res["feasible"], "stage": res["stage"],
                       "obj": res.get("objective"), "obj1": res.get("obj1"),
                       "obj2": res.get("obj2"), "obj3": res.get("obj3"),
                       "elapsed": dt, "per_block": pbt}, f)
        z1 = res.get("obj1")
        n_tardy = sum(1 for b in pbt if b["tardiness"]) if res["feasible"] else None
        summary.append((name, res["feasible"], res["stage"], z1,
                        res.get("obj2"), res.get("obj3"), n_tardy, dt))
        print(f"{name:9s} feas={res['feasible']} stage={res['stage']} "
              f"Z1={z1} Z2={res.get('obj2')} Z3={res.get('obj3')} "
              f"n_tardy={n_tardy} t={dt:.1f}s", flush=True)

    # write summary csv
    import csv
    with open(os.path.join(OUT, f"summary_{engine}_tl{int(tl)}.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["instance", "feasible", "stage", "Z1", "Z2", "Z3", "n_tardy", "elapsed"])
        w.writerows(summary)
    print("DONE", engine)


if __name__ == "__main__":
    main()
