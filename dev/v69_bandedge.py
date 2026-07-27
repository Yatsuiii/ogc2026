"""Test the ACTUAL shipped tardy_clear.clear() (S capped at min(Z1+4, 30)) on the
band-edge instances, not the uncapped rich_probe harness. Determines whether
raising _TARDY_MAX_Z1 above 24 is worth it for v69, or whether the S-cap makes it
a safe no-op there (per-instance, since S=30 max regardless of Z1 magnitude)."""
import contextlib
import io
import json
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v68")
import myalgorithm as M            # noqa: E402
import tardy_clear                 # noqa: E402
import utils                       # noqa: E402
from utils import Bay              # noqa: E402


def clean_check(prob, assignments):
    sol = {"operations": M._build_operations(assignments)}
    fast = (utils.check_collisions, utils.check_entry, utils.check_exit)
    utils.check_collisions = M._g_orig_collisions
    utils.check_entry = M._g_orig_entry
    utils.check_exit = M._g_orig_exit
    try:
        return utils.check_feasibility(prob, sol)
    finally:
        utils.check_collisions, utils.check_entry, utils.check_exit = fast


for spec in ("dev/instances2/prob_21.json", "dev/instances2/prob_24.json"):
    name = spec.split("/")[-1].replace(".json", "")
    prob = json.load(open(spec))
    t0 = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, 240)
    rcA = utils.check_feasibility(prob, sol)
    A = {}
    for t, ops in sol["operations"].items():
        for op in ops:
            a = A.setdefault(op["block_id"], {"block_id": op["block_id"]})
            if op["type"] == "ENTRY":
                a.update(bay_id=op["bay_id"], x=op["x"], y=op["y"],
                         orient_idx=op["orient_idx"], entry=int(float(t)))
            else:
                a["exit"] = int(float(t))
    print(f"{name} incumbent (240s pipeline): obj={rcA['objective']:.0f} "
          f"z1={rcA['obj1']:.0f} [{time.monotonic()-t0:.0f}s build]", flush=True)

    bay_of = tardy_clear.floor_bay_of(prob)
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    w = prob["weights"]
    with contextlib.redirect_stdout(io.StringIO()):
        state = M._assignment_start(prob, bays, prob["blocks"],
                                    M._bay_weights(prob["bays"]),
                                    w["w1"], w["w2"], w["w3"], bay_of,
                                    time.monotonic() + 30)
    sources = [A, state[0]] if state is not None else [A]

    t1 = time.monotonic()
    cand = tardy_clear.clear(prob, sources, time.monotonic() + 90.0,
                             ub=rcA["objective"], cap=8, target_bay=bay_of)
    if cand is None:
        print(f"{name} tardy_clear (capped S): no solve [{time.monotonic()-t1:.0f}s]",
              flush=True)
        continue
    rc2 = clean_check(prob, cand)
    if not rc2.get("feasible"):
        print(f"{name} tardy_clear (capped S): INFEASIBLE per clean checker",
              flush=True)
        continue
    dl = 100.0 * (rc2["objective"] - rcA["objective"]) / rcA["objective"]
    print(f"{name} tardy_clear (capped S): obj={rc2['objective']:.0f} "
          f"z1={rc2['obj1']:.0f} ({dl:+.2f}%) [{time.monotonic()-t1:.0f}s]",
          flush=True)
print("=== BANDEDGE DONE ===", flush=True)
