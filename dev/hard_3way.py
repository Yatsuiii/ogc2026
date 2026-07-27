"""Full-budget hard-instance comparison: v15 vs v16 vs v17, BARE ENGINE at a long budget.

Bare engine (not full pipeline) on purpose: locally the baseline greedy overruns dense instances
(prob_38 @120s: baseline 103s, engine 15s), so a full-pipeline A/B measures the laptop's baseline
overrun + thermal noise, NOT the engine speedup. Giving the engine the full long budget directly
reproduces the SERVER condition (fast baseline -> engine gets the budget) and shows what each
version actually reaches on hard instances. Versions run back-to-back per instance (interleaved)
so thermal drift hits all three equally. Env T (budget), REPS, INSTS (comma list).
"""
import json, os, sys, time, statistics, importlib.util
from contextlib import redirect_stdout
from io import StringIO

T = float(os.environ.get("T", "180"))
REPS = int(os.environ.get("REPS", "1"))
INSTS = os.environ.get("INSTS", "38,40,31").split(",")
VERSIONS = [("v15", "submission"), ("v16", "archive/submissions/submission_v16"), ("v17", "archive/submissions/submission_v17")]


def run(subdir, prob, T):
    for mod in ["myalgorithm", "utils", "baseline_greedy", "cpsat_repair", "_legacy_greedy"]:
        sys.modules.pop(mod, None)
    sys.path.insert(0, subdir)
    spec = importlib.util.spec_from_file_location("myalgorithm", f"{subdir}/myalgorithm.py")
    M = importlib.util.module_from_spec(spec); sys.modules["myalgorithm"] = M
    spec.loader.exec_module(M)
    import utils
    from utils import Bay
    bd = prob["blocks"]; w = prob["weights"]; bw = M._bay_weights(prob["bays"])
    bays = [Bay.from_dict(x, i) for i, x in enumerate(prob["bays"])]
    M._MAX_CANDIDATES_PER_ORIENT = 16
    triv = M._trivial_feasible(prob); a, bp, bs, bl = M._parse_solution(prob, triv)
    t = time.monotonic()
    with redirect_stdout(StringIO()):
        r0 = utils.check_feasibility(prob, triv)
        sol, _ = M._reinsertion_engine(prob, bays, bd, bw, w["w1"], w["w2"], w["w3"],
                                       a, bp, bs, bl, r0["objective"], t + T)
        r = utils.check_feasibility(prob, sol)
    sys.path.remove(subdir)
    return r["objective"], r["obj1"], r["feasible"]


def main():
    print(f"=== hard-instance 3-way: bare engine @{T:.0f}s x{REPS}  insts={INSTS} ===")
    for inst in INSTS:
        prob = json.load(open(f"dev/instances2/prob_{inst}.json"))
        results = {name: [] for name, _ in VERSIONS}
        z1s = {name: [] for name, _ in VERSIONS}
        for _ in range(REPS):
            for name, subdir in VERSIONS:          # interleaved per instance
                o, z, f = run(subdir, prob, T)
                assert f, f"INFEASIBLE {name} prob_{inst}"
                results[name].append(o); z1s[name].append(z)
        med = {n: statistics.median(results[n]) for n, _ in VERSIONS}
        zmed = {n: statistics.median(z1s[n]) for n, _ in VERSIONS}
        print(f"prob_{inst} ({len(prob['blocks'])}b/{len(prob['bays'])}bay):")
        for n, _ in VERSIONS:
            print(f"    {n}: obj={med[n]:.0f}  Z1={zmed[n]:.0f}")
        print(f"    >>> v16 vs v15: {100*(med['v16']-med['v15'])/med['v15']:+.1f}%  "
              f"| v17 vs v16: {100*(med['v17']-med['v16'])/med['v16']:+.1f}%  "
              f"| v17 vs v15: {100*(med['v17']-med['v15'])/med['v15']:+.1f}%")


if __name__ == "__main__":
    main()
