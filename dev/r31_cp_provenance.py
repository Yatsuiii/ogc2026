"""R3.1 CP-SAT provenance/proof audit.

Dev-only diagnostic. It reconstructs the production within-bay CP-SAT repair
model and the experimental cross-bay CP-SAT model for representative incumbents,
then records the solver status, bound, finite candidate domain, selected/frozen
blocks, horizon, modeled objective, and official full-check result after applying
the CP incumbent.

No submission source is modified.

Environment:
  SUB=archive/submissions/submission_v39
  INSTS=31,38,40
  ENGINE_T=60
  CPSAT_T=20
  WIN=15
  CANDS=6
  XWIN=8
  XCANDS=8
  ALT=1
  DST=0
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


def _base_assignments(M, prob, engine_t: float):
    import utils
    from utils import Bay

    blocks_data = prob["blocks"]
    weights = prob["weights"]
    bay_weights = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    triv = M._trivial_feasible(prob)
    assignments, bay_placed, bay_schedule, bay_loads = M._parse_solution(prob, triv)
    r0 = utils.check_feasibility(prob, triv)
    t0 = time.monotonic()
    with redirect_stdout(StringIO()):
        sol, _ = M._reinsertion_engine(
            prob, bays, blocks_data, bay_weights,
            weights["w1"], weights["w2"], weights["w3"],
            assignments, bay_placed, bay_schedule, bay_loads,
            r0["objective"], t0 + engine_t)
    assignments, _, _, _ = M._parse_solution(prob, sol)
    return assignments


def _official(M, prob, assignments):
    from utils import check_feasibility

    return check_feasibility(prob, {"operations": M._build_operations(assignments)})


def _within_bay_audit(M, prob, assignments, win: int, cands: int, cpsat_t: float):
    from ortools.sat.python import cp_model
    import cpsat_repair as C

    blocks_data = prob["blocks"]
    sel = C._select_window(prob, assignments, blocks_data, win, cands)
    if sel is None:
        return {"selected": False, "reason": "no tardy window"}
    bay_id, bay, window, frozen, cand, horizon = sel

    model = cp_model.CpModel()
    cmp = C._Cmp(model)
    pick, ent, ex = {}, {}, {}
    for b in window:
        for ci in range(len(cand[b])):
            pick[b, ci] = model.NewBoolVar(f"p_{b}_{ci}")
        model.AddExactlyOne(pick[b, ci] for ci in range(len(cand[b])))
        rel = blocks_data[b]["release_time"]
        proc = blocks_data[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, horizon, f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, horizon, f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)
    for i, b in enumerate(window):
        C._add_frozen(model, cmp, blocks_data, bay, cand, pick, ent, ex, b, frozen)
        for k in range(i + 1, len(window)):
            C._add_window_pair(
                model, cmp, blocks_data, bay, cand, pick, ent, ex, b, window[k])
    tard = []
    for b in window:
        t = model.NewIntVar(0, horizon, f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - blocks_data[b]["due_date"], 0])
        tard.append(t)
    model.Minimize(sum(tard))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)

    before = _official(M, prob, assignments)
    applied = None
    moved = None
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        trial = {bid: dict(a) for bid, a in assignments.items()}
        moved = 0
        for b in window:
            chosen = None
            for ci in range(len(cand[b])):
                if solver.Value(pick[b, ci]):
                    chosen = cand[b][ci]
                    break
            assert chosen is not None
            x, y, oi = chosen
            old = trial[b]
            if (old["x"], old["y"], old["orient_idx"], old["entry"], old["exit"]) != (
                    x, y, oi, solver.Value(ent[b]), solver.Value(ex[b])):
                moved += 1
            trial[b].update({
                "x": x, "y": y, "orient_idx": oi,
                "entry": solver.Value(ent[b]), "exit": solver.Value(ex[b]),
            })
        applied = _official(M, prob, trial)

    return {
        "selected": True,
        "bay_id": bay_id,
        "window": window,
        "window_size": len(window),
        "frozen_count": len(frozen),
        "candidate_counts": {str(b): len(cand[b]) for b in window},
        "candidate_count_total": sum(len(cand[b]) for b in window),
        "horizon": horizon,
        "status": solver.StatusName(status),
        "objective": solver.ObjectiveValue()
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        "best_bound": solver.BestObjectiveBound()
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        "wall_time": solver.WallTime(),
        "before_feasible": before.get("feasible"),
        "before_objective": before.get("objective"),
        "before_z1": before.get("obj1"),
        "applied_feasible": applied.get("feasible") if applied else None,
        "applied_objective": applied.get("objective") if applied else None,
        "applied_z1": applied.get("obj1") if applied else None,
        "changed_window_blocks": moved,
        "model_scope": "within one selected bay; exterior blocks frozen; finite generated candidates",
        "model_objective": "sum tardiness of selected window only",
    }


def _cross_bay_audit(M, prob, assignments, win: int, cands: int,
                     cpsat_t: float, alt: int, dst: int):
    from ortools.sat.python import cp_model
    from utils import Bay
    import xbay_repair as X

    blocks_data = prob["blocks"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    sel = X._select_window_xbay(
        prob, assignments, blocks_data, bays, win, cands, alt, dst)
    if sel is None:
        return {"selected": False, "reason": "no cross-bay window"}
    src, cand_bays, window, frozen_by_bay, cand, horizon = sel

    model = cp_model.CpModel()
    cmp = X._Cmp(model)
    pick, ent, ex = X._setup_vars(model, cand, window, blocks_data, horizon)
    for i, b in enumerate(window):
        X._add_frozen_xbay(
            model, cmp, blocks_data, bays, cand, pick, ent, ex, b, frozen_by_bay)
        for k in range(i + 1, len(window)):
            X._add_pair_xbay(
                model, cmp, blocks_data, bays, cand, pick, ent, ex, b, window[k])
    w1 = prob["weights"]["w1"]
    w3 = prob["weights"]["w3"]
    model.Minimize(X._objective(
        model, cand, pick, ex, window, blocks_data, horizon, w1, w3))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = cpsat_t
    solver.parameters.num_search_workers = 8
    status = solver.Solve(model)

    before = _official(M, prob, assignments)
    applied = None
    relocated = None
    changed = None
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        out = X._extract(solver, cand, pick, ent, ex, window)
        relocated = X._count_moved(out, cand)
        trial = {bid: dict(a) for bid, a in assignments.items()}
        changed = 0
        for b, (bj, x, y, oi, e, xx) in out.items():
            old = trial[b]
            if (old["bay_id"], old["x"], old["y"], old["orient_idx"],
                    old["entry"], old["exit"]) != (bj, x, y, oi, e, xx):
                changed += 1
            trial[b].update({
                "bay_id": bj, "x": x, "y": y, "orient_idx": oi,
                "entry": e, "exit": xx,
            })
        applied = _official(M, prob, trial)

    return {
        "selected": True,
        "source_bay": src,
        "candidate_bays": cand_bays,
        "window": window,
        "window_size": len(window),
        "frozen_by_bay_counts": {
            str(j): len(v) for j, v in frozen_by_bay.items() if v
        },
        "candidate_counts": {str(b): len(cand[b]) for b in window},
        "candidate_count_total": sum(len(cand[b]) for b in window),
        "horizon": horizon,
        "status": solver.StatusName(status),
        "objective": solver.ObjectiveValue()
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        "best_bound": solver.BestObjectiveBound()
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else None,
        "wall_time": solver.WallTime(),
        "before_feasible": before.get("feasible"),
        "before_objective": before.get("objective"),
        "before_z1": before.get("obj1"),
        "applied_feasible": applied.get("feasible") if applied else None,
        "applied_objective": applied.get("objective") if applied else None,
        "applied_z1": applied.get("obj1") if applied else None,
        "relocated_blocks": relocated,
        "changed_window_blocks": changed,
        "model_scope": "selected source/destination bays only; exterior blocks frozen; finite generated candidates",
        "model_objective": "w1*window tardiness + w3*window preference penalty; Z2 omitted",
    }


def main():
    sub = os.environ.get("SUB", "archive/submissions/submission_v39")
    instances = [
        int(part) for part in os.environ.get("INSTS", "31,38,40").split(",")
        if part.strip()
    ]
    engine_t = float(os.environ.get("ENGINE_T", "60"))
    cpsat_t = float(os.environ.get("CPSAT_T", "20"))
    win = int(os.environ.get("WIN", "15"))
    cands = int(os.environ.get("CANDS", "6"))
    xwin = int(os.environ.get("XWIN", "8"))
    xcands = int(os.environ.get("XCANDS", "8"))
    alt = int(os.environ.get("ALT", "1"))
    dst = int(os.environ.get("DST", "0"))

    M = _load_submission(sub)
    # dev/xbay_repair imports cpsat_repair and myalgorithm. Put dev after the
    # submission path so it can import xbay_repair without shadowing submission modules.
    if str(HERE) not in sys.path:
        sys.path.insert(1, str(HERE))

    output = {
        "submission": sub,
        "engine_t": engine_t,
        "cpsat_t": cpsat_t,
        "within_win": win,
        "within_cands": cands,
        "xbay_win": xwin,
        "xbay_cands": xcands,
        "xbay_alt": alt,
        "xbay_dst": dst,
        "instances": [],
    }
    for inst in instances:
        prob = json.loads(_instance_path(inst).read_text())
        assignments = _base_assignments(M, prob, engine_t)
        base = _official(M, prob, assignments)
        output["instances"].append({
            "instance": inst,
            "base_feasible": base.get("feasible"),
            "base_objective": base.get("objective"),
            "base_z1": base.get("obj1"),
            "within_bay": _within_bay_audit(
                M, prob, {bid: dict(a) for bid, a in assignments.items()},
                win, cands, cpsat_t),
            "cross_bay": _cross_bay_audit(
                M, prob, {bid: dict(a) for bid, a in assignments.items()},
                xwin, xcands, cpsat_t, alt, dst),
        })

    text = json.dumps(output, indent=2, sort_keys=True)
    out_path = os.environ.get("OUT")
    if out_path:
        Path(out_path).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
