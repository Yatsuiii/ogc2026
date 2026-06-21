"""CP-SAT sub-solver spike v1: re-optimize a contended window's placements AND times
jointly, minimizing real tardiness, validated against the grader.

Builds on v0 (dev/cpsat_spike.py proved the crane/collision encoding matches utils).
Here entry/exit are integer variables, so the pairwise crane/collision conflicts are
CONDITIONAL on temporal overlap, which is itself decided. For each block PAIR and each
candidate-position pair we precompute 5 time-independent geometric facts (spatial
collide; each obstructs the other's entry; each obstructs the other's exit) by calling
utils. We then gate each fact with reified time comparisons:

  spatial collide active iff co-present:        e_b < x_c AND e_c < x_b
  b entry blocked by c  iff c present at e_b:   e_c <= e_b < x_c
  b exit  blocked by c  iff c present at x_b:   e_c <  x_b <= x_c

Frozen context blocks keep fixed times (var-vs-constant comparisons). Objective =
w1 * sum tardiness over the window (Z2/Z3 unaffected: same bay, same block set).

The decisive read: does CP-SAT's window tardiness beat the engine's on prob_38?

Env: INST (38), DIR (instances2), BUDGET engine secs (180), WIN (12), CANDS (6),
     CPSAT_T solve secs (30).
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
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

INST = os.environ.get("INST", "38")
DIR = os.path.join(HERE, os.environ.get("DIR", "instances2"))
BUDGET = float(os.environ.get("BUDGET", "180"))
WIN = int(os.environ.get("WIN", "12"))
CANDS = int(os.environ.get("CANDS", "6"))
CPSAT_T = float(os.environ.get("CPSAT_T", "30"))


def _blk(bd, bid, x, y, oi):
    return Block(block_id=bid, block_data=bd[bid], x=int(round(x)), y=int(round(y)), orient_idx=oi)


def _gen_candidates(bd, bid, bay, frozen_blocks, real):
    cands = [(real["x"], real["y"], real["orient_idx"])]
    seen = {tuple(cands[0])}
    for oi in range(len(bd[bid]["shape"])):
        bb = bg._block_bbox(bd[bid], oi)
        if bb[2] - bb[0] > bay.width + 1e-6 or bb[3] - bb[1] > bay.height + 1e-6:
            continue
        for (px, py) in bg._candidate_positions(bay.width, bay.height, frozen_blocks, bb):
            key = (int(px), int(py), oi)
            if key not in seen and bay.contains_block(_blk(bd, bid, px, py, oi)):
                seen.add(key)
                cands.append(key)
            if len(cands) >= CANDS:
                return cands
    return cands


def _geo_flags(bay, Xb, Xc):
    """5 time-independent geometric facts for a candidate-position pair:
    (spatial collide, c obstructs b entry, b obstructs c entry,
     c obstructs b exit, b obstructs c exit)."""
    return (bool(check_collisions(bay, [Xb, Xc])),
            bool(check_entry(bay, [Xc], Xb, fast=True)),
            bool(check_entry(bay, [Xb], Xc, fast=True)),
            bool(check_exit(bay, [Xc], Xb, fast=True)),
            bool(check_exit(bay, [Xb], Xc, fast=True)))


class _Cmp:
    """Reified time comparisons. lt(a, q) returns a literal true iff a < q (integers,
    var or const), built as ge(a, q).Not() so callers compose strict-< conditions and
    _gate negates them back to the half-plane clause."""
    def __init__(self, model):
        self.m = model

    def ge(self, a, b):
        v = self.m.NewBoolVar("")
        self.m.Add(a >= b).OnlyEnforceIf(v)
        self.m.Add(a < b).OnlyEnforceIf(v.Not())
        return v

    def lt(self, a, b):
        return self.ge(a, b).Not()

    def le(self, a, b):
        return self.ge(b, a)


def _present_at_entry(cmp, eP, xP, eQ, idP, idQ):
    """Stage-5 present-set test: is block P present when block Q ENTERs at eQ?
    P present iff it entered no later than Q in replay order and has not yet exited:
    (eP < eQ, or eP==eQ with idP<idQ since lower id is processed first) AND xP > eQ."""
    earlier = cmp.le(eP, eQ) if idP < idQ else cmp.lt(eP, eQ)
    return [earlier, cmp.lt(eQ, xP)]


def _present_at_exit(cmp, eP, xP, xQ, idP, idQ):
    """Stage-5 present-set test: is block P present when block Q EXITs at xQ?
    P present iff it entered before xQ and is still present (xP > xQ, or xP==xQ with
    idP>idQ since same-time EXITs process in id order and P leaves after Q)."""
    still = cmp.ge(xP, xQ) if idP > idQ else cmp.lt(xQ, xP)
    return [cmp.lt(eP, xQ), still]


def _engine_solution(prob):
    """Engine solution, cached to /tmp keyed by (inst, budget) so debug iterations
    skip the multi-minute engine run."""
    import hashlib
    key = hashlib.md5(f"{INST}_{BUDGET}_{prob['name']}".encode()).hexdigest()[:12]
    path = f"/tmp/ogc_engine_{key}.json"
    if os.path.exists(path):
        return json.load(open(path))
    with redirect_stdout(StringIO()):
        sol = M.algorithm(prob, BUDGET)
    json.dump(sol, open(path, "w"))
    return sol


def _extract(prob):
    bd = prob["blocks"]
    sol = _engine_solution(prob)
    r0 = utils.check_feasibility(prob, sol)
    assert r0["feasible"]
    asg, _, _, _ = M._parse_solution(prob, sol)
    bayt = defaultdict(float)
    for bid, a in asg.items():
        bayt[a["bay_id"]] += max(0.0, a["exit"] - bd[bid]["due_date"])
    j = max(bayt, key=bayt.get)
    bay = Bay.from_dict(prob["bays"][j], j)
    ids = sorted([b for b, a in asg.items() if a["bay_id"] == j],
                 key=lambda b: max(0, asg[b]["exit"] - bd[b]["due_date"]), reverse=True)
    window = ids[:WIN]
    frozen = ids[WIN:]
    frozen_blocks = [_blk(bd, b, asg[b]["x"], asg[b]["y"], asg[b]["orient_idx"]) for b in frozen]
    eng_tard = sum(max(0, asg[b]["exit"] - bd[b]["due_date"]) for b in window)
    print(f"prob_{INST}: bay{j} ({len(ids)} blk, tard={bayt[j]:.0f}); window={WIN} "
          f"(engine window-tardiness={eng_tard})  frozen={len(frozen)}")
    return {"bd": bd, "asg": asg, "j": j, "bay": bay, "ids": ids, "window": window,
            "frozen": frozen, "frozen_blocks": frozen_blocks, "w1": prob["weights"]["w1"],
            "eng_tard": eng_tard, "H": max(asg[b]["exit"] for b in ids)}


def _gate(model, lits, active):
    """Forbid (all lits true AND all active conditions hold): OR of their negations.
    `active` are strict-< literals (cmp.lt); negating gives the >= half-plane clause."""
    model.AddBoolOr([x.Not() for x in lits] + [a.Not() for a in active])


def _pair_conds(cmp, eb, xb, b, ec, xc, c):
    """The 5 active conditions for a block pair, matching stage 5 exactly (with block-id
    tie-breaks at coincident times). Keys align with _geo_flags(bay, Xb, Xc) order."""
    return {
        "coll": [cmp.lt(eb, xc), cmp.lt(ec, xb)],          # time overlap (symmetric)
        "c_be": _present_at_entry(cmp, ec, xc, eb, c, b),  # c present at b's entry
        "b_ce": _present_at_entry(cmp, eb, xb, ec, b, c),  # b present at c's entry
        "c_bx": _present_at_exit(cmp, ec, xc, xb, c, b),   # c present at b's exit
        "b_cx": _present_at_exit(cmp, eb, xb, xc, b, c),   # b present at c's exit
    }


def _add_window_pair(model, cmp, ctx, cand, pick, ent, ex, b, c):
    """Conflicts for a window-window pair, both times variable."""
    bd, bay = ctx["bd"], ctx["bay"]
    cond = _pair_conds(cmp, ent[b], ex[b], b, ent[c], ex[c], c)
    for ci, (x1, y1, o1) in enumerate(cand[b]):
        Xb = _blk(bd, b, x1, y1, o1)
        for ck, (x2, y2, o2) in enumerate(cand[c]):
            flags = _geo_flags(bay, Xb, _blk(bd, c, x2, y2, o2))
            pb, pc = pick[b, ci], pick[c, ck]
            for flag, key in zip(flags, ("coll", "c_be", "b_ce", "c_bx", "b_cx")):
                if flag:
                    _gate(model, [pb, pc], cond[key])


def _add_frozen(model, cmp, ctx, cand, pick, ent, ex, b):
    """Conflicts for window block b (variable time) against each frozen block f (fixed
    times). Reuses _pair_conds with f's entry/exit as integer constants."""
    bd, bay, asg = ctx["bd"], ctx["bay"], ctx["asg"]
    for fb, Fb in zip(ctx["frozen"], ctx["frozen_blocks"]):
        ef, xf = asg[fb]["entry"], asg[fb]["exit"]
        cond = _pair_conds(cmp, ent[b], ex[b], b, ef, xf, fb)
        for ci, (x1, y1, o1) in enumerate(cand[b]):
            flags = _geo_flags(bay, _blk(bd, b, x1, y1, o1), Fb)
            pb = pick[b, ci]
            for flag, key in zip(flags, ("coll", "c_be", "b_ce", "c_bx", "b_cx")):
                if flag:
                    _gate(model, [pb], cond[key])


def _validate(prob, ctx, chosen, times):
    bd, asg, j, ids = ctx["bd"], ctx["asg"], ctx["j"], ctx["ids"]
    # Order-preserving remap: mini block-id order must equal original id order so that
    # Stage 5's coincident-time tie-break (lower id processed first) matches both the
    # real grader and the block-id tie-breaks the CP model encodes.
    order = sorted(ids)
    remap = {bid: i for i, bid in enumerate(order)}
    mini = {"name": "m", "bays": [prob["bays"][j]], "blocks": [bd[b] for b in order],
            "weights": prob["weights"]}
    masg = {}
    for bid in ids:
        x, y, oi = chosen.get(bid, (asg[bid]["x"], asg[bid]["y"], asg[bid]["orient_idx"]))
        e, xx = times.get(bid, (asg[bid]["entry"], asg[bid]["exit"]))
        masg[remap[bid]] = {"block_id": remap[bid], "bay_id": 0, "x": x, "y": y,
                            "orient_idx": oi, "entry": e, "exit": xx}
    return utils.check_feasibility(mini, {"operations": M._build_operations(masg)})


def main():
    prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
    ctx = _extract(prob)
    bd, bay, window, asg = ctx["bd"], ctx["bay"], ctx["window"], ctx["asg"]
    cand = {b: _gen_candidates(bd, b, bay, ctx["frozen_blocks"], asg[b]) for b in window}

    model = cp_model.CpModel()
    cmp = _Cmp(model)
    pick, ent, ex = {}, {}, {}
    for b in window:
        for ci in range(len(cand[b])):
            pick[b, ci] = model.NewBoolVar(f"p_{b}_{ci}")
        model.AddExactlyOne(pick[b, ci] for ci in range(len(cand[b])))
        rel, proc = bd[b]["release_time"], bd[b]["processing_time"]
        ent[b] = model.NewIntVar(rel, ctx["H"], f"e_{b}")
        ex[b] = model.NewIntVar(rel + proc, ctx["H"], f"x_{b}")
        model.Add(ex[b] >= ent[b] + proc)

    wl = list(window)
    for i in range(len(wl)):
        _add_frozen(model, cmp, ctx, cand, pick, ent, ex, wl[i])
        for k in range(i + 1, len(wl)):
            _add_window_pair(model, cmp, ctx, cand, pick, ent, ex, wl[i], wl[k])

    tard = []
    for b in window:
        t = model.NewIntVar(0, ctx["H"], f"t_{b}")
        model.AddMaxEquality(t, [ex[b] - bd[b]["due_date"], 0])
        tard.append(t)
    model.Minimize(sum(tard))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = CPSAT_T
    solver.parameters.num_search_workers = 8
    st = solver.Solve(model)
    print(f"  CP-SAT status={solver.StatusName(st)}  obj={solver.ObjectiveValue() if st in (cp_model.OPTIMAL, cp_model.FEASIBLE) else 'NA'}")
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print("  NO SOLUTION (over-constrained bug)."); return

    chosen = {b: cand[b][ci] for b in window for ci in range(len(cand[b])) if solver.Value(pick[b, ci])}
    times = {b: (solver.Value(ent[b]), solver.Value(ex[b])) for b in window}
    cp_tard = sum(max(0, times[b][1] - bd[b]["due_date"]) for b in window)
    print(f"  window ids={sorted(window)}")
    print("  window times: " + ", ".join(f"{b}:[{times[b][0]},{times[b][1]}]o{chosen[b][2]}" for b in sorted(window)))
    rv = _validate(prob, ctx, chosen, times)
    print(f"  engine window-tardiness={ctx['eng_tard']}  CP-SAT window-tardiness={cp_tard}  "
          f"(delta={ctx['eng_tard'] - cp_tard:+d})")
    print(f"  VALIDATION (grader on full bay): feasible={rv['feasible']} stage={rv.get('stage')}")
    if rv["feasible"] and cp_tard < ctx["eng_tard"]:
        print("  >>> v1 WIN: CP-SAT beat the engine on the window AND it is grader-feasible.")
    elif rv["feasible"]:
        print("  >>> v1 feasible but no tardiness gain (window may be at its optimum).")
    else:
        print(f"  >>> v1 INFEASIBLE decode: {rv.get('violations', [])[:2]}")


if __name__ == "__main__":
    main()
