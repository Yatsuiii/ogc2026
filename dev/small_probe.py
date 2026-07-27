"""P2-analog mechanism probe: does full_cpsat break a small-instance plateau?

Runs the v63 pipeline on a small Z1=0 instance with full_cpsat off/on and
compares both against the geometry-free assignment floor (min w2*Z2 + w3*Z3
over bay assignments, no geometry) -- the analog of the 31,368 plateau value.
"""
import io
import contextlib
import json
import os
import sys
import time

MODE = sys.argv[1]        # "off" | "on" | "floor"
PATH = sys.argv[2]
BUDGET = float(sys.argv[3]) if len(sys.argv) > 3 else 180.0

prob = json.load(open(PATH))
name = os.path.basename(PATH).replace(".json", "")

if MODE == "floor":
    # Mirrors the checker exactly: u_j = avg_bay_area / area_j, float workloads,
    # obj2 = floor(max pairwise |u_j1*L_j1 - u_j2*L_j2|). Everything scaled by
    # SC=10**4 so the integer model preserves the checker's precision.
    from ortools.sat.python import cp_model
    bd = prob["blocks"]
    w2, w3 = prob["weights"]["w2"], prob["weights"]["w3"]
    nb = len(prob["bays"])
    areas = [d["width"] * d["height"] for d in prob["bays"]]
    avg_area = sum(areas) / nb
    u = [avg_area / a for a in areas]
    SC = 10**4
    m = cp_model.CpModel()
    pick = {(b, j): m.NewBoolVar(f"p{b}_{j}") for b in range(len(bd)) for j in range(nb)}
    for b in range(len(bd)):
        m.AddExactlyOne(pick[b, j] for j in range(nb))
    max_wl = sum(x["workload"] for x in bd)
    wload = []  # u_j * L_j, scaled by SC
    for j in range(nb):
        lv = m.NewIntVar(0, int(u[j] * max_wl * SC) + 1, f"L{j}")
        m.Add(lv == sum(round(u[j] * bd[b]["workload"] * SC) * pick[b, j]
                        for b in range(len(bd))))
        wload.append(lv)
    z2s = m.NewIntVar(0, int(max(u) * max_wl * SC) + 1, "z2s")
    for j1 in range(nb):
        for j2 in range(nb):
            if j1 != j2:
                m.Add(z2s >= wload[j1] - wload[j2])
    z2 = m.NewIntVar(0, int(max(u) * max_wl) + 1, "z2")  # floor(z2s / SC)
    m.AddDivisionEquality(z2, z2s, SC)
    z3 = sum(pick[b, j] * (max(bd[b]["bay_preferences"]) - bd[b]["bay_preferences"][j])
             for b in range(len(bd)) for j in range(nb))
    m.Minimize(int(w2) * z2 + int(w3) * z3)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 60
    s.parameters.num_search_workers = 8
    st = s.Solve(m)
    tag = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "feasible"}.get(st, "none")
    print(f"{name} floor: w2*Z2+w3*Z3 >= {s.ObjectiveValue():.0f} ({tag})", flush=True)
    sys.exit(0)

os.environ["OGC_FULL_CPSAT"] = "1" if MODE == "on" else "0"
sys.path.insert(0, "archive/submissions/submission_v63")
import myalgorithm as M            # noqa: E402
import utils                       # noqa: E402

t0 = time.monotonic()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sol = M.algorithm(prob, BUDGET)
rc = utils.check_feasibility(prob, sol)
fired = [ln for ln in buf.getvalue().splitlines() if "cpsat" in ln.lower() or "CP-SAT" in ln]
print(f"{name} {MODE:3s}: obj={rc['objective']:.0f} "
      f"Z1={rc['obj1']:.0f} Z2={rc['obj2']:.0f} Z3={rc['obj3']:.0f} "
      f"[{time.monotonic()-t0:.0f}s]", flush=True)
for ln in fired:
    print(f"    {ln}", flush=True)
