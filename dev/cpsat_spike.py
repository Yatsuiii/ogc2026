"""CP-SAT feasibility spike (v0): prove the crane/collision encoding matches the
grader before building a full CP-SAT sub-solver.

Plan: take a real engine solution, pick the most-contended window of blocks in the
tardiest bay, generate candidate placements per window block, precompute pairwise
conflicts (spatial collision + crane entry/exit obstruction) via utils' OWN check
functions at the blocks' FIXED times, let CP-SAT pick a globally-consistent
candidate per block, then rebuild the FULL bay and validate with check_feasibility.

v0 holds entry/exit fixed, so it cannot improve the objective -- its only job is to
confirm: (1) the conflict oracle is conservative (CP-SAT's choice always passes the
real check), and (2) the plumbing (candidate gen, mini-instance, decode) is correct.
If v0 validates, v1 adds time variables + tardiness objective.

Env: INST (default 4), DIR (instances), BUDGET engine secs (60), WIN window size (10),
     CANDS candidates per block (8), CPSAT_T solve secs (10).
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO

from ortools.sat.python import cp_model

HERE = os.path.dirname(__file__)
SUB = os.path.normpath(os.path.join(HERE, "..", "submission"))
sys.path.insert(0, SUB)

import baseline_greedy as bg  # noqa: E402
import myalgorithm as M  # noqa: E402
import utils  # noqa: E402
from utils import Bay, Block, check_collisions, check_entry, check_exit  # noqa: E402

INST = os.environ.get("INST", "4")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances"))
BUDGET = float(os.environ.get("BUDGET", "60"))
WIN = int(os.environ.get("WIN", "10"))
CANDS = int(os.environ.get("CANDS", "8"))
CPSAT_T = float(os.environ.get("CPSAT_T", "10"))


def _blk(blocks_data, bid, x, y, oi):
    return Block(block_id=bid, block_data=blocks_data[bid],
                 x=int(round(x)), y=int(round(y)), orient_idx=oi)


def _gen_candidates(blocks_data, bid, bay, frozen_blocks, real):
    """Individually bay-valid (x, y, orient) placements for block bid. Always includes
    the real placement so a feasible selection exists; pads with positions from the
    baseline candidate generator across orientations."""
    cands = [(real["x"], real["y"], real["orient_idx"])]
    seen = {(real["x"], real["y"], real["orient_idx"])}
    bd = blocks_data[bid]
    for oi in range(len(bd["shape"])):
        bb = bg._block_bbox(bd, oi)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        if bw > bay.width + 1e-6 or bh > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key in seen:
                continue
            if bay.contains_block(_blk(blocks_data, bid, px, py, oi)):
                seen.add(key)
                cands.append((int(px), int(py), oi))
            if len(cands) >= CANDS:
                return cands
    return cands


def _pair_conflict(bay, Xi, ei, xi, Xk, ek, xk) -> bool:
    """Conservative pairwise infeasibility for two placed blocks at FIXED times.
    Mirrors _incr_feasible_insert's per-block predicates (proven 0 false-feasibles)."""
    # spatial collision while both present
    if ek < xi and ei < xk and check_collisions(bay, [Xi, Xk]):
        return True
    # i's entry obstructed by k present at e_i
    if ek <= ei < xk and check_entry(bay, [Xk], Xi, fast=True):
        return True
    # k's entry obstructed by i present at e_k
    if ei <= ek < xi and check_entry(bay, [Xi], Xk, fast=True):
        return True
    # i's exit obstructed by k present at x_i
    if ek < xi <= xk and check_exit(bay, [Xk], Xi, fast=True):
        return True
    # k's exit obstructed by i present at x_k
    if ei < xk <= xi and check_exit(bay, [Xi], Xk, fast=True):
        return True
    return False


def _extract_window(prob):
    """Run the engine, pick the tardiest bay, split its blocks into a re-optimizable
    window and a frozen context. Returns a context dict."""
    bd = prob["blocks"]
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, BUDGET)
        r0 = utils.check_feasibility(prob, sol)
    assert r0["feasible"], "engine produced infeasible base"
    asg, _, _, _ = M._parse_solution(prob, sol)
    from collections import defaultdict
    bayt = defaultdict(float)
    for bid, a in asg.items():
        bayt[a["bay_id"]] += max(0.0, a["exit"] - bd[bid]["due_date"])
    j = max(bayt, key=bayt.get) if any(bayt.values()) else 0
    bay = Bay.from_dict(prob["bays"][j], j)
    ids = [bid for bid, a in asg.items() if a["bay_id"] == j]
    ids.sort(key=lambda b: (asg[b]["exit"] - asg[b]["entry"]), reverse=True)
    window = set(ids[:WIN])
    frozen = [b for b in ids if b not in window]
    frozen_blocks = [_blk(bd, b, asg[b]["x"], asg[b]["y"], asg[b]["orient_idx"]) for b in frozen]
    print(f"prob_{INST}: bay{j} ({len(ids)} blocks, tardiness={bayt[j]:.0f}), "
          f"window={len(window)} frozen={len(frozen)}")
    return {"bd": bd, "asg": asg, "j": j, "bay": bay, "ids": ids,
            "window": window, "frozen": frozen, "frozen_blocks": frozen_blocks}


def _add_conflicts(model, pick, ctx, cand):
    """Add conflict constraints (window-frozen and window-window). Returns the count."""
    bd, asg, bay = ctx["bd"], ctx["asg"], ctx["bay"]
    window, frozen, frozen_blocks = ctx["window"], ctx["frozen"], ctx["frozen_blocks"]
    nconf = 0
    for b in window:
        eb, xb = asg[b]["entry"], asg[b]["exit"]
        for ci, (x, y, oi) in enumerate(cand[b]):
            Xb = _blk(bd, b, x, y, oi)
            for fb, Fb in zip(frozen, frozen_blocks):
                if _pair_conflict(bay, Xb, eb, xb, Fb, asg[fb]["entry"], asg[fb]["exit"]):
                    model.Add(pick[b, ci] == 0)
                    nconf += 1
                    break
    wl = list(window)
    for ii in range(len(wl)):
        for kk in range(ii + 1, len(wl)):
            b, c = wl[ii], wl[kk]
            eb, xb, ec, xc = asg[b]["entry"], asg[b]["exit"], asg[c]["entry"], asg[c]["exit"]
            for ci, (x1, y1, o1) in enumerate(cand[b]):
                Xb = _blk(bd, b, x1, y1, o1)
                for ck, (x2, y2, o2) in enumerate(cand[c]):
                    if _pair_conflict(bay, Xb, eb, xb, _blk(bd, c, x2, y2, o2), ec, xc):
                        model.AddBoolOr(pick[b, ci].Not(), pick[c, ck].Not())
                        nconf += 1
    return nconf


def _validate(prob, ctx, chosen):
    """Rebuild the full bay (chosen window + frozen) as a mini-instance and run the
    real grader on it. Returns the check_feasibility result."""
    bd, asg, j, ids = ctx["bd"], ctx["asg"], ctx["j"], ctx["ids"]
    remap = {bid: idx for idx, bid in enumerate(ids)}
    mini_prob = {"name": "mini", "bays": [prob["bays"][j]],
                 "blocks": [bd[bid] for bid in ids], "weights": prob["weights"]}
    mini_asg = {}
    for bid in ids:
        x, y, oi = chosen.get(bid, (asg[bid]["x"], asg[bid]["y"], asg[bid]["orient_idx"]))
        mini_asg[remap[bid]] = {"block_id": remap[bid], "bay_id": 0, "x": x, "y": y,
                                "orient_idx": oi, "entry": asg[bid]["entry"], "exit": asg[bid]["exit"]}
    return utils.check_feasibility(mini_prob, {"operations": M._build_operations(mini_asg)})


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    ctx = _extract_window(prob)
    bd, asg, bay, window = ctx["bd"], ctx["asg"], ctx["bay"], ctx["window"]
    cand = {b: _gen_candidates(bd, b, bay, ctx["frozen_blocks"], asg[b]) for b in window}
    print(f"  candidates/block: {[len(cand[b]) for b in window]}")

    model = cp_model.CpModel()
    pick = {(b, ci): model.NewBoolVar(f"p_{b}_{ci}") for b in window for ci in range(len(cand[b]))}
    for b in window:
        model.AddExactlyOne(pick[b, ci] for ci in range(len(cand[b])))
    print(f"  conflict constraints: {_add_conflicts(model, pick, ctx, cand)}")

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = CPSAT_T
    st = solver.Solve(model)
    print(f"  CP-SAT status: {solver.StatusName(st)}")
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print("  NO SOLUTION -- encoding over-constrained (bug).")
        return

    chosen = {b: cand[b][ci] for b in window for ci in range(len(cand[b])) if solver.Value(pick[b, ci])}
    moved = sum(1 for b in window if chosen[b] != (asg[b]["x"], asg[b]["y"], asg[b]["orient_idx"]))
    print(f"  CP-SAT moved {moved}/{len(window)} window blocks off their original placement")

    rv = _validate(prob, ctx, chosen)
    print(f"  VALIDATION (full grader on bay sub-instance): feasible={rv['feasible']} "
          f"stage={rv.get('stage')}")
    print("  >>> v0 PASS: encoding matches grader." if rv["feasible"]
          else f"  >>> v0 FAIL: {rv.get('violations', [])[:2]}")


if __name__ == "__main__":
    main()
