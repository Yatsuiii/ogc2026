"""
Full-40 validation: schedule_first (and release) as keep-best construction seeds.

For every instance: engine-final Z1 from EDD/free, schedule_first/free, release/free
(engine to convergence, OGC_MAX_OUTER, deterministic). keep-best = min over seeds.
By construction keep-best <= EDD-only, so this measures the IMPROVEMENT of adding
the seeds and confirms monotonicity (zero regressions). Writes incremental CSV.
"""
import contextlib
import csv
import io
import os
import sys
import time

os.environ.setdefault("OGC_MAX_OUTER", "3")
os.environ.setdefault("OGC_MAX_RESTARTS", "0")
os.environ.setdefault("PYTHONHASHSEED", "0")

from ogc_lib import ROOT, all_instance_names, load  # noqa: E402

SUB = os.path.join(ROOT, "archive/submissions/submission_v26")
if SUB not in sys.path:
    sys.path.insert(0, SUB)
with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # noqa: E402
from utils import Bay, check_feasibility  # noqa: E402
import pack  # noqa: E402
import strategies as S  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "experiments")


def engine_final(prob, sol, budget):
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob["bays"])]
    bw = M._bay_weights(prob["bays"])
    w1, w2, w3 = (prob["weights"][k] for k in ("w1", "w2", "w3"))
    r0 = check_feasibility(prob, sol)
    if not r0["feasible"]:
        return None
    a, bp, bs, bl = M._parse_solution(prob, sol)
    with contextlib.redirect_stdout(io.StringIO()):
        cand, _ = M._reinsertion_engine(prob, bays, prob["blocks"], bw, w1, w2, w3,
                                        a, bp, bs, bl, r0["objective"],
                                        time.monotonic() + budget)
    rc = check_feasibility(prob, cand)
    return rc["obj1"] if rc["feasible"] else None


def main():
    budget = float(os.environ.get("AB_BUDGET", "20"))
    names = sys.argv[1:] or all_instance_names()
    path = os.path.join(OUT, "full40_seed_validation.csv")
    f = open(path, "w", newline="")
    wr = csv.writer(f)
    wr.writerow(["instance", "edd", "schedule_first", "release", "keepbest",
                 "delta_pct_vs_edd", "winner"])
    wins = regress = 0
    for name in names:
        prob = load(name)
        pack.set_slot_mode("asap")
        res = {}
        for nm, ofn in [("edd", S.order_edd), ("schedule_first", S.order_schedule_first),
                        ("release", S.order_release)]:
            sol, _ = pack.pack(prob, ofn(prob), assign=None)
            res[nm] = engine_final(prob, sol, budget)
        vals = {k: v for k, v in res.items() if v is not None}
        edd = res["edd"]
        kb_name = min(vals, key=vals.get)
        kb = vals[kb_name]
        delta = ((kb - edd) / edd * 100) if (edd and edd > 0) else 0.0
        if edd is not None and kb < edd - 1e-9:
            wins += 1
        if edd is not None and kb > edd + 1e-9:
            regress += 1  # impossible by construction; sanity flag
        wr.writerow([name, res["edd"], res["schedule_first"], res["release"], kb,
                     round(delta, 1), kb_name])
        f.flush()
        print(f"{name:9s} edd={edd} sf={res['schedule_first']} rel={res['release']} "
              f"keepbest={kb} ({delta:+.1f}% vs edd, by {kb_name})", flush=True)
    f.close()
    print(f"\nkeep-best beat EDD on {wins}/{len(names)}; regressions (should be 0): {regress}")
    print("wrote", path)


if __name__ == "__main__":
    main()
