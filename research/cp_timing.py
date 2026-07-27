"""
Clean, scalable, MONOTONE tier-2 test: fix the converged engine's PLACEMENT
(x,y,orient -> exact geometry/crane), extract the true conflict graph (pairs that
cannot be co-present), and let CP-SAT re-choose ENTRY times to minimize tardiness.

No geometry variables => faithful (uses the real conflict predicate, so nesting the
engine uses is preserved), scalable, and the engine's own schedule is feasible =>
warm-start is monotone (CP can only improve). Answers: does GLOBAL re-timing over the
fixed layout beat the engine's LOCAL timing?
"""
import contextlib
import io
import os
import sys
import time

from ortools.sat.python import cp_model

from ogc_lib import ROOT, load

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M
from utils import Bay, Block, check_feasibility  # noqa: E402


def _conflict(bay, bi, bk):
    """True if blocks bi,bk (fixed placements) cannot be co-present. The clean,
    ORDER-INDEPENDENT constraint is same-layer spatial collision (Stage-4): if their
    footprints overlap they can never share a time instant. (Crane obstruction is
    order-dependent -- it constrains the enter/exit ORDER within co-presence, not
    co-presence itself -- so it is not a time-disjunction and is omitted here.)"""
    return bool(M._fast_collisions(bay, [bi, bk]))


def _parse(prob, sol):
    ent, ext, bayof, plc = {}, {}, {}, {}
    for t_str, ops in sol["operations"].items():
        t = int(t_str)
        for op in ops:
            if op["type"] == "ENTRY":
                ent[op["block_id"]] = t; bayof[op["block_id"]] = op["bay_id"]
                plc[op["block_id"]] = (op["x"], op["y"], op["orient_idx"])
            else:
                ext[op["block_id"]] = t
    return ent, ext, bayof, plc


def _add_crane_constraints(m, bay, bids, blk, bd, e):
    """Directional crane ordering (Stage 2/3): if B obstructs A's entry/exit sweep at
    the fixed positions, A must not enter/exit while B is present."""
    def not_present(lhs, ek, pk, bo, strict_start):
        # lhs must be strictly-before ek (no same-time tie for entry obstructions,
        # which Stage-5 replay would order by block_id) OR at/after ek's exit.
        m.Add(lhs <= ek - (1 if strict_start else 0)).OnlyEnforceIf(bo)
        m.Add(lhs >= ek + pk).OnlyEnforceIf(bo.Not())
    for a in range(len(bids)):
        for c in range(a + 1, len(bids)):
            i, k = bids[a], bids[c]
            pi, pk = bd[i]["processing_time"], bd[k]["processing_time"]
            if M._fast_entry(bay, [blk[k]], blk[i], fast=True):
                not_present(e[i], e[k], pk, m.NewBoolVar(""), True)
            if M._fast_entry(bay, [blk[i]], blk[k], fast=True):
                not_present(e[k], e[i], pi, m.NewBoolVar(""), True)
            if M._fast_exit(bay, [blk[i], blk[k]], blk[i], fast=True):
                not_present(e[i] + pi, e[k], pk, m.NewBoolVar(""), False)
            if M._fast_exit(bay, [blk[i], blk[k]], blk[k], fast=True):
                not_present(e[k] + pk, e[i], pi, m.NewBoolVar(""), False)


def solve_bay_timing(prob, bay_id, bids, ent, plc, tl, horizon):
    bd = prob["blocks"]
    bay = Bay.from_dict(prob["bays"][bay_id], bay_id)
    blk = {i: Block(block_id=i, block_data=bd[i], x=int(plc[i][0]), y=int(plc[i][1]),
                    orient_idx=plc[i][2]) for i in bids}
    # conflict graph (exact geometry)
    conf = []
    for a in range(len(bids)):
        for c in range(a + 1, len(bids)):
            i, k = bids[a], bids[c]
            if _conflict(bay, blk[i], blk[k]):
                conf.append((i, k))
    m = cp_model.CpModel()
    e, tard = {}, {}
    eng_tard = 0
    for i in bids:
        b = bd[i]
        e[i] = m.NewIntVar(b["release_time"], horizon - b["processing_time"], f"e{i}")
        m.AddHint(e[i], ent[i])
        tard[i] = m.NewIntVar(0, horizon, f"t{i}")
        m.Add(tard[i] >= e[i] + b["processing_time"] - b["due_date"])
        eng_tard += max(0, ent[i] + b["processing_time"] - b["due_date"])
    # collision pairs: cannot be co-present (Stage 4) -> time-disjoint
    for (i, k) in conf:
        pi, pk = bd[i]["processing_time"], bd[k]["processing_time"]
        b1 = m.NewBoolVar("")
        m.Add(e[i] + pi <= e[k]).OnlyEnforceIf(b1)
        m.Add(e[k] + pk <= e[i]).OnlyEnforceIf(b1.Not())
    _add_crane_constraints(m, bay, bids, blk, bd, e)
    m.Minimize(sum(tard.values()))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = tl
    s.parameters.num_search_workers = 8
    st = s.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return eng_tard, None, s.StatusName(st), len(conf), None
    cp_t = sum(int(s.Value(tard[i])) for i in bids)
    new_ent = {i: int(s.Value(e[i])) for i in bids}
    return eng_tard, cp_t, s.StatusName(st), len(conf), new_ent


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_38"
    eb = float(sys.argv[2]) if len(sys.argv) > 2 else 60
    tl = float(sys.argv[3]) if len(sys.argv) > 3 else 60
    prob = load(name)
    t0 = time.time()
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, eb)
    r = check_feasibility(prob, sol)
    print(f"{name}: converged engine Z1={r['obj1']:.0f} ({time.time()-t0:.0f}s)")
    ent, ext, bayof, plc = _parse(prob, sol)
    by_bay = {}
    for i in ent:
        by_bay.setdefault(bayof[i], []).append(i)
    # horizon must cover the engine's latest exit (tardy blocks sit past due) + slack
    maxproc = max(prob["blocks"][i]["processing_time"] for i in ent)
    horizon = max(ext.values()) + maxproc + 5
    te = tc = 0
    new_entries = {}
    for j in sorted(by_bay):
        bids = by_bay[j]
        et, ct, stt, nconf, ne = solve_bay_timing(prob, j, bids, ent, plc, tl, horizon)
        te += et
        tc += ct if ct is not None else et
        for i in bids:
            new_entries[i] = ne[i] if ne else ent[i]
        d = f"{(ct-et)/et*100:+.0f}%" if (ct is not None and et) else ""
        print(f"  bay {j}: n={len(bids):3d} conf={nconf:4d} engine={et:6.0f} CP={ct} {d} [{stt}]")
    print(f"TOTAL re-timing (fixed layout): engine={te:.0f} CP={tc} => {(tc-te)/te*100:+.1f}%")

    # --- REBUILD full solution with CP entries (exit=entry+proc), REAL feasibility check ---
    # Use the codebase's _build_operations so the ops dict is TIME-SORTED and EXIT-before-ENTRY
    # (check_feasibility parses in insertion order and only records exit_time after the ENTRY).
    assigns = []
    for i in new_entries:
        b = prob["blocks"][i]
        en = new_entries[i]
        x, y, o = plc[i]
        assigns.append({"block_id": i, "bay_id": bayof[i], "x": x, "y": y, "orient_idx": o,
                        "entry_time": en, "exit_time": en + b["processing_time"]})
    rc = check_feasibility(prob, {"operations": M.bg._build_operations(assigns)})
    print(f"REBUILT CP solution: feasible={rc['feasible']} stage={rc['stage']} "
          f"Z1={rc.get('obj1')} (engine Z1 was {r['obj1']:.0f})")
    if not rc["feasible"]:
        from collections import Counter
        st = Counter(v.split(':')[0] for v in rc["violations"][:200])
        print(f"  violations by stage: {dict(st)} (first: {rc['violations'][0][:90]})")


if __name__ == "__main__":
    main()
