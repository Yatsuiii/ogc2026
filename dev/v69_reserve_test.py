"""Test the SHARED-deadline loop (as shipped) at reserve=90s vs 180s on prob_14's
cached incumbent, uncontended. Answers: does the 90s reserve cut pass 2 short, and
does more reserve buy more passes / lower Z1?"""
import contextlib
import io
import json
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v69")
import myalgorithm as M            # noqa: E402
import tardy_clear                 # noqa: E402
import utils                       # noqa: E402
from utils import Bay              # noqa: E402

prob = json.load(open("dev/instances/prob_14.json"))
A = {int(k): v for k, v in json.load(open("dev/cache_prob_14_A.json")).items()}


def clean_check(assignments):
    sol = {"operations": M._build_operations(assignments)}
    fast = (utils.check_collisions, utils.check_entry, utils.check_exit)
    utils.check_collisions = M._g_orig_collisions
    utils.check_entry = M._g_orig_entry
    utils.check_exit = M._g_orig_exit
    try:
        return utils.check_feasibility(prob, sol)
    finally:
        utils.check_collisions, utils.check_entry, utils.check_exit = fast


rc0 = clean_check(A)
best_box = [{"operations": M._build_operations(A)}]
bay_of = tardy_clear.floor_bay_of(prob)
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
w = prob["weights"]
with contextlib.redirect_stdout(io.StringIO()):
    state = M._assignment_start(prob, bays, prob["blocks"], M._bay_weights(prob["bays"]),
                                w["w1"], w["w2"], w["w3"], bay_of, time.monotonic() + 60)
floor_source = state[0]

for reserve in (90.0, 180.0):
    deadline = time.monotonic() + reserve
    best_sol, best_obj = {"operations": M._build_operations(A)}, rc0["objective"]
    n_pass = 0
    t_start = time.monotonic()
    while (deadline - time.monotonic()) > 15.0:
        n_pass += 1
        assignments, _, _, _ = M._parse_solution(prob, best_sol)
        sources = [assignments, floor_source]
        cand = tardy_clear.clear(prob, sources, deadline, ub=best_obj, cap=8,
                                 target_bay=bay_of)
        if cand is None:
            print(f"  reserve={reserve:.0f}s pass{n_pass}: no solve", flush=True)
            break
        cand_sol = {"operations": M._build_operations(cand)}
        rc = clean_check(cand)
        if not (rc["feasible"] and rc["objective"] < best_obj - 1e-6):
            print(f"  reserve={reserve:.0f}s pass{n_pass}: no improvement", flush=True)
            break
        best_sol, best_obj = cand_sol, rc["objective"]
        print(f"  reserve={reserve:.0f}s pass{n_pass}: obj={best_obj:.0f} "
              f"z1={rc['obj1']:.0f} [{time.monotonic()-t_start:.0f}s elapsed]",
              flush=True)
        if rc["obj1"] <= 0:
            break
    dl = 100.0 * (best_obj - rc0["objective"]) / rc0["objective"]
    print(f"reserve={reserve:.0f}s FINAL: obj={best_obj:.0f} ({dl:+.2f}%) "
          f"in {n_pass} pass(es), {time.monotonic()-t_start:.0f}s used", flush=True)
print("=== RESERVE TEST DONE ===", flush=True)
