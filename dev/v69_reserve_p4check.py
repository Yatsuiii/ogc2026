"""Companion check: does a bigger _TARDY_T reserve cost a Phase-4-dependent
instance ground? Runs prob_31 (documented Phase-4/xbay-sensitive dense instance,
Z1 in the hundreds -> Phase 10 fires under the raised gate too) end-to-end at
OGC_TARDY_T=90 vs 180, same wall budget (300s) both times."""
import contextlib
import io
import json
import os
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v69")

for reserve in ("90", "180"):
    os.environ["OGC_TARDY_T"] = reserve
    for mod in list(sys.modules):
        if mod in ("myalgorithm", "tardy_clear"):
            del sys.modules[mod]
    import myalgorithm as M  # noqa: E402
    import utils             # noqa: E402
    prob = json.load(open("dev/instances2/prob_31.json"))
    t0 = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, 300)
    rc = utils.check_feasibility(prob, sol)
    print(f"prob_31 OGC_TARDY_T={reserve}: obj={rc['objective']:.0f} "
          f"z1={rc['obj1']:.0f} z2={rc['obj2']:.0f} z3={rc['obj3']:.0f} "
          f"[{time.monotonic()-t0:.0f}s]", flush=True)
print("=== P4CHECK DONE ===", flush=True)
