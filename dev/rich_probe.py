"""P2 mechanism probe: can a joint CP-SAT over partition-spanning candidates beat
the converged pipeline on a packed small instance?

Flow: (A) full pipeline incumbent, (B) exact floor-partition realization via
_assignment_start, (C) engine settle of B. Candidates = A UNION B UNION C, timing
free. If the joint solve lands strictly below A's checker objective (and ideally
near the partition floor), the rich-candidate mechanism is proven and graduates
toward a size-gated submission phase. Usage:
    python dev/rich_probe.py dev/small_p31_n70.json [pipe_t] [solve_t]
"""
import contextlib
import io
import json
import os
import sys
import time

PATH = sys.argv[1]
PIPE_T = float(sys.argv[2]) if len(sys.argv) > 2 else 180.0
SOLVE_T = float(sys.argv[3]) if len(sys.argv) > 3 else 300.0
name = os.path.basename(PATH).replace(".json", "")

if os.environ.get("RICH_DENSE", "0") == "1":
    os.environ.setdefault("RICH_TARDY", "1")
    os.environ.setdefault("RICH_FLOORBAY", "1")
    os.environ.setdefault("RICH_CAP", "12")
    os.environ.setdefault("RICH_PITCH", "1")
    os.environ.setdefault("RICH_WORKERS", "8")
    os.environ.setdefault("RICH_NO_BC", "0")

os.environ["OGC_FULL_CPSAT"] = "0"
sys.path.insert(0, "archive/submissions/submission_v63")
import myalgorithm as M            # noqa: E402
import utils                       # noqa: E402
from utils import Bay              # noqa: E402
import rich_cpsat                  # noqa: E402
from ortools.sat.python import cp_model  # noqa: E402

prob = json.load(open(PATH))
bd = prob["blocks"]
w = prob["weights"]
w1, w2, w3 = w["w1"], w["w2"], w["w3"]
nb = len(prob["bays"])


def ops_to_assign(sol):
    out = {}
    for t, ops in sol["operations"].items():
        for op in ops:
            a = out.setdefault(op["block_id"], {"block_id": op["block_id"]})
            if op["type"] == "ENTRY":
                a.update(bay_id=op["bay_id"], x=op["x"], y=op["y"],
                         orient_idx=op["orient_idx"], entry=int(float(t)))
            else:
                a["exit"] = int(float(t))
    return out


def floor_bay_of():
    """Exact checker-matched partition floor (same model as small_probe/floor_realize).
    Returns (floor_value, bay_of)."""
    areas = [d["width"] * d["height"] for d in prob["bays"]]
    avg_area = sum(areas) / nb
    u = [avg_area / a for a in areas]
    m = cp_model.CpModel()
    pick = {(b, j): m.NewBoolVar(f"p{b}_{j}") for b in range(len(bd)) for j in range(nb)}
    for b in range(len(bd)):
        m.AddExactlyOne(pick[b, j] for j in range(nb))
    max_wl = sum(x["workload"] for x in bd)
    S = rich_cpsat.SC
    wload = []
    for j in range(nb):
        lv = m.NewIntVar(0, int(u[j] * max_wl * S) + 1, f"L{j}")
        m.Add(lv == sum(round(u[j] * bd[b]["workload"] * S) * pick[b, j]
                        for b in range(len(bd))))
        wload.append(lv)
    z2s = m.NewIntVar(0, int(max(u) * max_wl * S) + 1, "z2s")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                m.Add(z2s >= wload[j1] - wload[j2])
    z2 = m.NewIntVar(0, int(max(u) * max_wl) + 1, "z2")
    m.AddDivisionEquality(z2, z2s, S)
    z3 = sum(pick[b, j] * (max(bd[b]["bay_preferences"]) - bd[b]["bay_preferences"][j])
             for b in range(len(bd)) for j in range(nb))
    m.Minimize(int(w2) * z2 + int(w3) * z3)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 60
    s.parameters.num_search_workers = 8
    st = s.Solve(m)
    assert st in (cp_model.OPTIMAL, cp_model.FEASIBLE), "floor solve failed"
    return s.ObjectiveValue(), {b: next(j for j in range(nb) if s.Value(pick[b, j]))
                                for b in range(len(bd))}


def checked(assignments):
    """Validate against the ORGANIZER's geometry, not myalgorithm's compiled patch.
    The patch deliberately over-rejects borderline touches (v21 engine tradeoff),
    which mislabeled a truly-feasible prob_14 solution as Stage-5 infeasible. The
    fast patch stays active for the pipeline/build (conservative = sound there);
    only final validation swaps the originals back in."""
    sol = {"operations": M._build_operations(assignments)}
    fast = (utils.check_collisions, utils.check_entry, utils.check_exit)
    utils.check_collisions = M._g_orig_collisions
    utils.check_entry = M._g_orig_entry
    utils.check_exit = M._g_orig_exit
    try:
        return utils.check_feasibility(prob, sol)
    finally:
        utils.check_collisions, utils.check_entry, utils.check_exit = fast


def report(tag, rc, floor):
    if not rc.get("feasible") or rc.get("obj2") is None:
        # Print everything the checker gave us -- the failure reason is the point.
        print(f"{name} {tag}: INFEASIBLE per checker: "
              f"{ {k: v for k, v in rc.items() if k != 'operations'} }", flush=True)
        return
    tie = w2 * rc["obj2"] + w3 * rc["obj3"]
    print(f"{name} {tag}: obj={rc['objective']:.0f} Z1={rc['obj1']:.0f} "
          f"tiebreak={tie:.0f} (floor {floor:.0f}) feasible={rc['feasible']}",
          flush=True)


# --- A: converged pipeline incumbent (cached across probe iterations) -------
cache = f"dev/cache_{name}_A.json"
if os.path.exists(cache) and os.environ.get("RICH_FRESH_A", "0") != "1":
    A = {int(k): v for k, v in json.load(open(cache)).items()}
    rcA = checked(A)
    if not rcA.get("feasible"):
        A = None
        rcA = None
        src_tag = ""
    else:
        src_tag = "A(cached)"
else:
    A = None
    rcA = None
    src_tag = ""
if A is None:
    t0 = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        solA = M.algorithm(prob, PIPE_T)
    rcA = utils.check_feasibility(prob, solA)
    A = ops_to_assign(solA)
    json.dump(A, open(cache, "w"))
    src_tag = f"A(pipeline {PIPE_T:.0f}s)"
floor, bay_of = floor_bay_of()
report(src_tag, rcA, floor)

# --- B: floor-partition realization; C: its engine settle -------------------
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bw = M._bay_weights(prob["bays"])
sources = [A]
stage = os.environ.get("RICH_STAGE", "abc").lower()
state = None
if os.environ.get("RICH_NO_BC", "0") != "1":
    state = M._assignment_start(prob, bays, bd, bw, w1, w2, w3, bay_of,
                                time.monotonic() + 120)
if state is not None:
    B = state[0]
    rcB = checked(B)
    off = sum(1 for b, a in B.items() if a["bay_id"] != bay_of[b])
    print(f"{name} B(floor-realized): off_target={off}/{len(bd)} "
          f"obj={rcB['objective']:.0f} Z1={rcB['obj1']:.0f}", flush=True)
    if rcB["feasible"] and "b" in stage:
        sources.append(B)
    res = None
    with contextlib.redirect_stdout(io.StringIO()):
        res = M._restart_candidate(prob, bays, bd, bw, w1, w2, w3, state,
                                   time.monotonic() + 60)
    if res is not None and res[1] is not None and res[1].get("feasible"):
        C = ops_to_assign(res[0])
        report("C(floor-settled)", res[1], floor)
        if "c" in stage:
            sources.append(C)

# --- joint rich solve --------------------------------------------------------
cand = rich_cpsat.merge_candidates(bd, bays, sources)

# Decisive floor-feasibility test: force every block into its floor-partition bay
# (drop all other bays' candidates), enrich that bay with a rich grid, require Z1=0.
# Feasible => an on-time packing of the floor partition EXISTS (candidate generation
# is the weakness). Infeasible => the floor is structurally unpackable on-time (the
# 3x pipeline->floor gap is an unreachable relaxation, P2 attack dead on packed).
if os.environ.get("RICH_FORCE_FLOOR", "0") == "1":
    rich_cpsat.enrich_floor(bd, bays, cand, bay_of,
                            cap=int(os.environ.get("RICH_CAP", "40")),
                            pitch=int(os.environ.get("RICH_PITCH", "3")))
    empty = [b for b in cand if not cand[b][bay_of[b]]]
    print(f"{name} force-floor: {len(empty)}/{len(bd)} blocks CANNOT fit their "
          f"floor bay at all", flush=True)
    best, tag, bound = rich_cpsat.solve_rich(
        prob, cand, hint=A, cpsat_t=SOLVE_T, z1_zero=True,
        workers=int(os.environ.get("RICH_WORKERS", "16")))
    if best is None:
        print(f"{name} FLOOR VERDICT: {tag} (no on-time floor packing found)",
              flush=True)
    else:
        rcF = checked(best)
        report("FLOOR-PACKED", rcF, floor)
        print(f"{name} FLOOR VERDICT: on-time floor packing EXISTS, tiebreak="
              f"{w2*rcF['obj2']+w3*rcF['obj3']:.0f} (floor {floor:.0f})", flush=True)
    sys.exit(0)

S = None
note = ""
if os.environ.get("RICH_TARDY", "0") == "1":
    # Exact tardy-clearing mode: mixed objective, tardiness budget from the
    # incumbent, repack freedom only in the tardy blocks' time neighborhoods.
    # Default S = min(sound bound, Z1(A)): reaches every Z1-non-increasing
    # solution (per-block tardiness <= total Z1(A)) and keeps windows tight.
    # RICH_S overrides.
    S = max(1, int(min((rcA["objective"] - floor) // w1, rcA["obj1"])))
    if os.environ.get("RICH_S"):
        S = int(os.environ["RICH_S"])
    tb = bay_of if os.environ.get("RICH_FLOORBAY", "0") == "1" else None
    nt, nr = rich_cpsat.enrich_window(bd, bays, cand, A, S,
                                      cap=int(os.environ.get("RICH_CAP", "10")),
                                      pitch=int(os.environ.get("RICH_PITCH", "1")),
                                      target_bay=tb)
    n_diff = sum(1 for b in A if A[b]["bay_id"] != bay_of[b])
    note = f" tardy={nt} rich={nr}"
elif os.environ.get("RICH_FULL", "0") == "1":
    rich_cpsat.enrich_all(bd, bays, cand, cap=int(os.environ.get("RICH_CAP", "12")),
                          pitch=int(os.environ.get("RICH_PITCH", "1")))
    S = int((rcA["objective"] - floor) // w1) if rcA.get("objective") is not None else None
    n_diff = sum(1 for b in A if A[b]["bay_id"] != bay_of[b])
else:
    n_diff = rich_cpsat.enrich_targeted(bd, bays, cand, bay_of, A,
                                        cap=int(os.environ.get("RICH_CAP", "16")))
sizes = [sum(len(cand[b][j]) for j in range(nb)) for b in cand]
print(f"{name} cand: sources={len(sources)} floor-diff={n_diff}/{len(bd)} "
      f"S={S}{note} A split Z1={rcA['obj1']:.0f}(w1={w1}) "
      f"Z2={rcA['obj2']:.0f}(w2={w2}) Z3={rcA['obj3']:.0f}(w3={w3}) "
      f"per-block min/avg/max = "
      f"{min(sizes)}/{sum(sizes)/len(sizes):.1f}/{max(sizes)}", flush=True)

t1 = time.monotonic()
z1z = os.environ.get("RICH_Z1ZERO", "1") == "1" and rcA["obj1"] == 0
best, tag, bound = rich_cpsat.solve_rich(prob, cand, hint=A, cpsat_t=SOLVE_T,
                                         ub=rcA["objective"], tard_budget=S,
                                         z1_zero=z1z,
                                         workers=int(os.environ.get("RICH_WORKERS", "16")))
print(f"{name} solve mode: z1_zero={z1z}", flush=True)
print(f"{name} solve: {tag} bound={bound} [{time.monotonic()-t1:.0f}s]", flush=True)
if best is not None:
    json.dump({str(k): v for k, v in best.items()},
              open(f"dev/rich_{name}_best.json", "w"))
    rcR = checked(best)
    report("RICH", rcR, floor)
    if rcR.get("feasible") and rcR.get("objective") is not None:
        dl = 100.0 * (rcR["objective"] - rcA["objective"]) / max(1.0, rcA["objective"])
        moved = sum(1 for b in best if best[b]["bay_id"] != A[b]["bay_id"])
        print(f"{name} verdict: {dl:+.2f}% vs A; {moved}/{len(bd)} blocks changed bay",
              flush=True)
    else:
        print(f"{name} verdict: solution saved to dev/rich_{name}_best.json for "
              f"forensics", flush=True)
