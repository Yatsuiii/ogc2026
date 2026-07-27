"""v69 composition probes, sequential to keep each solve uncontended.

Probe 1 (iterated clearing): simulate the v69 loop on prob_14's cached incumbent
at server-realistic 90s slices -- does pass 2 clear the z1=1 remainder that the
v68 gate run left?

Probe 2 (gate raise): run the dev tardy probe on prob_21/24 (Z1~92/56, above the
shipped <=24 gate). Any material landing -> raising _TARDY_MAX_Z1 puts hidden
mid-tardiness cells in range; a build-timeout or no-solve = the band edge is real.
"""
import contextlib
import io
import json
import subprocess
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v68")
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


rc = clean_check(A)
print(f"p14 pass0 (cached A): obj={rc['objective']:.0f} z1={rc['obj1']:.0f}",
      flush=True)
bay_of = tardy_clear.floor_bay_of(prob)
bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
w = prob["weights"]
with contextlib.redirect_stdout(io.StringIO()):
    state = M._assignment_start(prob, bays, prob["blocks"],
                                M._bay_weights(prob["bays"]),
                                w["w1"], w["w2"], w["w3"], bay_of,
                                time.monotonic() + 60)
B = state[0]
inc, ub = A, rc["objective"]
for p in range(1, 4):
    t0 = time.monotonic()
    cand = tardy_clear.clear(prob, [inc, B], time.monotonic() + 90.0,
                             ub=ub, cap=8, target_bay=bay_of)
    if cand is None:
        print(f"p14 pass{p}: no solve (z1 exhausted or timeout) "
              f"[{time.monotonic()-t0:.0f}s]", flush=True)
        break
    rc2 = clean_check(cand)
    if not rc2.get("feasible"):
        print(f"p14 pass{p}: INFEASIBLE per clean checker", flush=True)
        break
    print(f"p14 pass{p}: obj={rc2['objective']:.0f} z1={rc2['obj1']:.0f} "
          f"[{time.monotonic()-t0:.0f}s]", flush=True)
    if rc2["objective"] >= ub - 1e-6:
        print(f"p14 pass{p}: no improvement, loop ends", flush=True)
        break
    inc, ub = cand, rc2["objective"]

# --- Probe 2: band-edge instances via the dev probe (fresh subprocesses) ----
for spec in ("dev/instances2/prob_21.json", "dev/instances2/prob_24.json"):
    print(f"=== {spec} ===", flush=True)
    env = {"RICH_TARDY": "1", "RICH_CAP": "8", "PATH": "/usr/bin:/bin"}
    import os
    env.update({k: v for k, v in os.environ.items() if k not in env})
    r = subprocess.run([sys.executable, "dev/rich_probe.py", spec, "300", "600"],
                       capture_output=True, text=True, env=env)
    print(r.stdout, flush=True)
    if r.returncode != 0:
        print(r.stderr[-2000:], flush=True)
print("=== V69 PROBES DONE ===", flush=True)
