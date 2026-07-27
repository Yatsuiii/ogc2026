"""Cross-bay relocate-with-ejection: the move the engine's per-partition attractor lacks.

The shipped engine's cross-bay move is single-block reinsertion (propose A's best bay);
its ejection chain (_try_eject_chain, default OFF) keeps a tardy block in its OWN bay and
evicts the hogs. Neither RELOCATES a tardy block to a different, less-congested bay when
that bay is full at the block's window. This pass does exactly that:

  for each tardy block A (most-tardy first):
    for each other bay jB that A fits:
      try moving A into jB (best slot). If jB is full at A's on-time window, EJECT one
      obstructor C from jB (rehome C anywhere) to open the slot. Keep the move iff it is
      incrementally feasible AND strictly lowers the approx objective (keep-best => no
      regression). Verified at the end with the real check_feasibility.

Probe question: does ONE such pass over a CONVERGED incumbent find any Z1 the engine's
own search missed? If yes, the attractor has cross-bay headroom (integrate as a pass);
if 0 moves / no Z1 drop, the incumbent is cross-bay-optimal too and throughput is the lever.
"""
import contextlib
import io
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "..", "archive/submissions/submission_v29"))

from ogc_lib import load  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
check_feasibility = M.check_feasibility


def _setup(prob_info):
    w = prob_info["weights"]
    bays = [M.Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    return w["w1"], w["w2"], w["w3"], bays, M._bay_weights(prob_info["bays"])


def _target_obstructors(A, jB, assignments, bd, cap=4):
    """Blocks in bay jB present during A's feasible window [release_A, due_A) -- evicting
    one could open an on-time slot for A. Biggest space hogs first."""
    rA, dA = bd[A]["release_time"], bd[A]["due_date"]
    obs = [oid for oid, oa in assignments.items()
           if oa["bay_id"] == jB and oa["exit"] > rA and oa["entry"] < dA]
    obs.sort(key=lambda o: -bd[o]["workload"])
    return obs[:cap]


def _attempt(A, jB, C, due, cur_tard, start_obj, ctx):
    """Try relocating A into jB (ejecting C if not None, rehoming it anywhere). Returns
    True having mutated state to a strictly-better config, else False leaving state as found."""
    prob, bays, bd, bw, w1, w2, w3, asg, bp, bs, bl = ctx
    snap = M._snapshot_state(asg, bp, bs, bl)
    M._remove_block(A, asg, bp, bs, bl, bd)
    if C is not None:
        M._remove_block(C, asg, bp, bs, bl, bd)
    newA = M._try_place_block(A, prob, bays, bp, bs, bl, bw, w1, w2, w3, restrict_bay=jB)
    ok = (newA is not None and max(0, newA["exit"] - due) < cur_tard
          and M._incr_feasible_insert(prob, bays, asg, A, newA))
    if ok:
        M._insert_block(newA, bp, bs, bl, bd, asg)
        if C is not None:
            newC = M._try_place_block(C, prob, bays, bp, bs, bl, bw, w1, w2, w3)
            ok = newC is not None and M._incr_feasible_insert(prob, bays, asg, C, newC)
            if ok:
                M._insert_block(newC, bp, bs, bl, bd, asg)
        if ok and M._compute_objective_approx(prob, asg, bl, bw) < start_obj - 1e-6:
            return True
    M._restore_state(snap, asg, bp, bs, bl)
    return False


def _try_relocate_one(A, start_obj, ctx, deadline):
    prob, bays, bd, bw, w1, w2, w3, asg, bp, bs, bl = ctx
    jA = asg[A]["bay_id"]
    due = bd[A]["due_date"]
    cur_tard = max(0, asg[A]["exit"] - due)
    if cur_tard <= 0:
        return False
    for jB in range(len(bays)):
        if jB == jA or time.monotonic() >= deadline:
            continue
        if _attempt(A, jB, None, due, cur_tard, start_obj, ctx):
            return True
        for C in _target_obstructors(A, jB, asg, bd):
            if _attempt(A, jB, C, due, cur_tard, start_obj, ctx):
                return True
    return False


def xbay_relocate_pass(prob, bays, bd, bw, w1, w2, w3, asg, bp, bs, bl, deadline):
    ctx = (prob, bays, bd, bw, w1, w2, w3, asg, bp, bs, bl)
    tardy = sorted([bid for bid, a in asg.items() if a["exit"] > bd[bid]["due_date"]],
                   key=lambda b: -(asg[b]["exit"] - bd[b]["due_date"]))
    moves = 0
    for A in tardy:
        if time.monotonic() >= deadline:
            break
        if A not in asg or asg[A]["exit"] <= bd[A]["due_date"]:
            continue
        start_obj = M._compute_objective_approx(prob, asg, bl, bw)
        if _try_relocate_one(A, start_obj, ctx, deadline):
            moves += 1
    return moves


def run(name, budget=150.0, pass_time=90.0):
    prob = load(name)
    w1, w2, w3, bays, bw = _setup(prob)
    bd = prob["blocks"]
    t0 = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, budget)
    r0 = check_feasibility(prob, sol)
    asg, bp, bs, bl = M._parse_solution(prob, sol)
    n_tardy = sum(1 for bid, a in asg.items() if a["exit"] > bd[bid]["due_date"])
    moves = xbay_relocate_pass(prob, bays, bd, bw, w1, w2, w3, asg, bp, bs, bl,
                               time.monotonic() + pass_time)
    with contextlib.redirect_stdout(io.StringIO()):
        r1 = check_feasibility(prob, {"operations": M._build_operations(asg)})
    z1 = f"{r1['obj1']:.0f}" if r1["feasible"] else "INFEAS"
    d = ((r1["obj1"] - r0["obj1"]) / r0["obj1"] * 100) if r1["feasible"] and r0["obj1"] else 0.0
    print(f"{name:9s} converged Z1={r0['obj1']:.0f} (tardy={n_tardy}) "
          f"-> xbay-relocate Z1={z1} ({d:+.1f}%, {moves} moves) [{time.monotonic()-t0:.0f}s]")


if __name__ == "__main__":
    names = sys.argv[1].split(",") if len(sys.argv) > 1 else ["prob_38"]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 150.0
    for nm in names:
        run(nm, budget=budget)
