"""Does cp_retime.retime() actually EXECUTE now (post key-fix), and does it deliver
anything close to the -19%..-60% Z1 its docstring cites from standalone research?
Tests on the SAME dense instances that research cited: prob_38, prob_40, prob_27.
Uses the REAL wiring (_parse_solution's actual output), not synthetic data.
"""
import contextlib
import io
import json
import sys
import time

sys.path.insert(0, "archive/submissions/submission_v69")
import myalgorithm as M   # noqa: E402
import cp_retime          # noqa: E402
import utils              # noqa: E402

for spec, dirn in (("prob_38", "instances2"), ("prob_40", "instances2"),
                   ("prob_27", "instances2")):
    prob = json.load(open(f"dev/{dirn}/{spec}.json"))
    t0 = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, 120)
    rc0 = utils.check_feasibility(prob, sol)
    print(f"{spec} incumbent (120s pipeline): obj={rc0['objective']:.0f} "
          f"z1={rc0['obj1']:.0f} [{time.monotonic()-t0:.0f}s]", flush=True)
    if not rc0["feasible"] or rc0["obj1"] <= 0:
        print(f"{spec}: skip (infeasible or already Z1=0)", flush=True)
        continue

    assignments, _, _, _ = M._parse_solution(prob, sol)
    t1 = time.monotonic()
    try:
        n = cp_retime.retime(prob, assignments, time.monotonic() + 90.0, per_bay_t=15.0)
    except Exception as e:  # noqa: BLE001
        print(f"{spec} cp_retime EXCEPTION: {e!r} [{time.monotonic()-t1:.0f}s]", flush=True)
        continue
    print(f"{spec} cp_retime: {n} bay(s) improved [{time.monotonic()-t1:.0f}s]", flush=True)
    if n <= 0:
        print(f"{spec}: retime ran cleanly but found nothing (genuine, not a crash)",
              flush=True)
        continue
    cand_sol = {"operations": M._build_operations(assignments)}
    rc1 = utils.check_feasibility(prob, cand_sol)
    if not rc1["feasible"]:
        print(f"{spec}: retime output INFEASIBLE per checker, stage={rc1.get('stage')}",
              flush=True)
        continue
    dl = 100.0 * (rc1["objective"] - rc0["objective"]) / rc0["objective"]
    dz1 = 100.0 * (rc1["obj1"] - rc0["obj1"]) / rc0["obj1"] if rc0["obj1"] else 0
    print(f"{spec} AFTER cp_retime: obj={rc1['objective']:.0f} ({dl:+.2f}%) "
          f"z1={rc1['obj1']:.0f} (z1 {dz1:+.2f}%)", flush=True)
print("=== CPRETIME FIX TEST DONE ===", flush=True)
