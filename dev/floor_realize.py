"""Crux probe: is the partition-floor bay assignment geometrically realizable?

Solves the exact geometry-free partition optimum (same model as small_probe floor),
forces that bay_of through _assignment_start (from-scratch construction honoring the
target), engine-settles, and reports how close the result lands to the floor. This
measures the one thing the board-P2 gap hinges on: whether the plateau value the
field found corresponds to a realizable packing of the floor partition.
"""
import io
import contextlib
import json
import sys
import time

PATH = sys.argv[1]
SETTLE = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
name = PATH.split("/")[-1].replace(".json", "")

prob = json.load(open(PATH))
bd = prob["blocks"]
w = prob["weights"]
w1, w2, w3 = w["w1"], w["w2"], w["w3"]
nb = len(prob["bays"])

# --- 1. exact partition floor + its bay_of --------------------------------
from ortools.sat.python import cp_model

areas = [d["width"] * d["height"] for d in prob["bays"]]
avg_area = sum(areas) / nb
u = [avg_area / a for a in areas]
SC = 10**4
m = cp_model.CpModel()
pick = {(b, j): m.NewBoolVar(f"p{b}_{j}") for b in range(len(bd)) for j in range(nb)}
for b in range(len(bd)):
    m.AddExactlyOne(pick[b, j] for j in range(nb))
max_wl = sum(x["workload"] for x in bd)
wload = []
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
z2 = m.NewIntVar(0, int(max(u) * max_wl) + 1, "z2")
m.AddDivisionEquality(z2, z2s, SC)
z3 = sum(pick[b, j] * (max(bd[b]["bay_preferences"]) - bd[b]["bay_preferences"][j])
         for b in range(len(bd)) for j in range(nb))
m.Minimize(int(w2) * z2 + int(w3) * z3)
s = cp_model.CpSolver()
s.parameters.max_time_in_seconds = 60
s.parameters.num_search_workers = 8
st = s.Solve(m)
assert st in (cp_model.OPTIMAL, cp_model.FEASIBLE), "floor solve failed"
floor = s.ObjectiveValue()
bay_of = {b: next(j for j in range(nb) if s.Value(pick[b, j]))
          for b in range(len(bd))}
print(f"{name}: floor={floor:.0f}", flush=True)

# --- 2. realize bay_of from scratch ----------------------------------------
sys.path.insert(0, "archive/submissions/submission_v63")
import myalgorithm as M            # noqa: E402
import utils                       # noqa: E402
from utils import Bay              # noqa: E402

bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
bw = M._bay_weights(prob["bays"])

state = M._assignment_start(prob, bays, bd, bw, w1, w2, w3, bay_of,
                            time.monotonic() + 120)
assert state is not None
assignments = state[0]
off = sum(1 for b, a in assignments.items() if a["bay_id"] != bay_of[b])
sol = {"operations": M._build_operations(assignments)}
rc = utils.check_feasibility(prob, sol)
tie = w2 * rc["obj2"] + w3 * rc["obj3"]
print(f"{name} realized: off_target={off}/{len(bd)} feasible={rc['feasible']} "
      f"obj={rc['objective']:.0f} Z1={rc['obj1']:.0f} "
      f"tiebreak={tie:.0f} (floor {floor:.0f})", flush=True)

# --- 3. engine settle -------------------------------------------------------
res = None
with contextlib.redirect_stdout(io.StringIO()):
    res = M._restart_candidate(prob, bays, bd, bw, w1, w2, w3, state,
                               time.monotonic() + SETTLE)
if res is not None:
    sol2, rc2 = res
    if rc2 is not None and rc2.get("feasible"):
        tie2 = w2 * rc2["obj2"] + w3 * rc2["obj3"]
        print(f"{name} settled : obj={rc2['objective']:.0f} Z1={rc2['obj1']:.0f} "
              f"tiebreak={tie2:.0f} (floor {floor:.0f})", flush=True)
    else:
        print(f"{name} settled : infeasible-or-none", flush=True)
else:
    print(f"{name} settled : engine returned None", flush=True)
