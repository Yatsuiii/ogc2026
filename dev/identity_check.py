"""Full-pipeline identity: v27 (Py slot) vs v28 (C slot) at FIXED workload.
Same OGC_MAX_OUTER/RESTARTS/seed => must produce byte-identical objectives if the C
slot search is an exact drop-in across engine + restarts + tail phases."""
import contextlib
import importlib.util
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["OGC_MAX_OUTER"] = "3"
os.environ["OGC_MAX_RESTARTS"] = "4"
os.environ["OGC_GUROBI"] = "0"
os.environ["OGC_CPSAT"] = "0"
os.environ["PYTHONHASHSEED"] = "0"


def run(sub, name, tl):
    p = os.path.join(HERE, "..", sub)
    if p not in sys.path:
        sys.path.insert(0, p)
    spec = importlib.util.spec_from_file_location("myalgorithm", os.path.join(p, "myalgorithm.py"))
    M = importlib.util.module_from_spec(spec)
    sys.modules["myalgorithm"] = M
    with contextlib.redirect_stdout(io.StringIO()):
        spec.loader.exec_module(M)
    import utils
    k = int(name.split("_")[1])
    path = os.path.join(HERE, "instances2" if k > 20 else "training_instances/train", f"{name}.json")
    prob = json.load(open(path))
    with contextlib.redirect_stdout(io.StringIO()):
        sol = M.algorithm(prob, tl)
        r = utils.check_feasibility(prob, sol)
    for m in ("myalgorithm", "utils", "baseline_greedy", "_legacy_greedy", "cpsat_repair"):
        sys.modules.pop(m, None)
    sys.path.remove(p)
    return r["feasible"], r.get("objective")


if __name__ == "__main__":
    name = sys.argv[1]
    tl = float(sys.argv[2]) if len(sys.argv) > 2 else 120
    os.environ["OGC_FASTSLOT_SO"] = os.path.join(
        HERE, "_fastslot.cpython-314-x86_64-linux-gnu.so")
    f27, o27 = run("archive/submissions/submission_v27", name, tl)
    f28, o28 = run("archive/submissions/submission_v28", name, tl)
    ok = (f27 == f28 and o27 == o28)
    print(f"{name}: {'IDENTICAL' if ok else 'DIFFER !!'}  v27=({f27},{o27})  v28=({f28},{o28})",
          flush=True)
