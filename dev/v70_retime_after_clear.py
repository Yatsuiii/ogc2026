"""Does mip_retime find residual Z1 headroom AFTER tardy_clear, on the newly-reachable
"small Z1, Z2/Z3-heavy" class? Both phases have historically been gated on the SAME
tardiness-dominance flag (w1*Z1 > 0.5*obj) -- an instance in this class has NEVER had
retime applied, ever. retime only re-times entries/exits on a FIXED layout (never moves
blocks, so Z2/Z3 untouched) -- a natural complement, not a duplicate, of tardy_clear's
position+timing joint solve. Test on prob_22 (partial clear in the earlier suite) and
prob_14 (full clear -- expect retime to correctly no-op there, confirming it's not
just re-finding the same fix).
"""
import contextlib
import io
import json
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v69")
import myalgorithm as M            # noqa: E402
import mip_retime                  # noqa: E402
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


for spec, dirn in (("prob_14", "instances"), ("prob_22", "instances2"),
                   ("prob_29", "instances2")):
    prob = json.load(open(f"dev/{dirn}/{spec}.json"))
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
    print(f"{spec} incumbent (240s pipeline): obj={rcA['objective']:.0f} "
          f"z1={rcA['obj1']:.0f} [{time.monotonic()-t0:.0f}s]", flush=True)
    if rcA["obj1"] <= 0:
        print(f"{spec}: incumbent already Z1=0, skipping (not this class this roll)",
              flush=True)
        continue

    # tardy_clear (as Phase 10 would run it)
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
        print(f"{spec} tardy_clear: no solve [{time.monotonic()-t1:.0f}s]", flush=True)
        continue
    rcT = clean_check(prob, cand)
    print(f"{spec} after tardy_clear: obj={rcT['objective']:.0f} z1={rcT['obj1']:.0f} "
          f"[{time.monotonic()-t1:.0f}s]", flush=True)

    if rcT["obj1"] <= 0:
        print(f"{spec}: tardy_clear already hit Z1=0, retime should no-op (sanity check)",
              flush=True)

    # retime on TOP of tardy_clear's output
    t2 = time.monotonic()
    try:
        n = mip_retime.retime(prob, cand, time.monotonic() + 60.0, per_bay_t=12.0)
    except Exception as e:  # noqa: BLE001
        print(f"{spec} retime error: {e}", flush=True)
        continue
    if n <= 0:
        print(f"{spec} retime: no bays changed [{time.monotonic()-t2:.0f}s]", flush=True)
        continue
    cand_sol = {"operations": M._build_operations(cand)}
    rcR = utils.check_feasibility(prob, cand_sol)
    dl = 100.0 * (rcR["objective"] - rcT["objective"]) / rcT["objective"] if rcT["objective"] else 0
    print(f"{spec} after retime ({n} bays): obj={rcR['objective']:.0f} "
          f"z1={rcR['obj1']:.0f} ({dl:+.2f}% vs post-clear) [{time.monotonic()-t2:.0f}s]",
          flush=True)
print("=== RETIME-AFTER-CLEAR DONE ===", flush=True)
