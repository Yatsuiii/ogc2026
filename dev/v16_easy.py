"""Confirm v16 (bbox cache) does NOT regress easy/medium instances: byte-identical per call +
converge-before-deadline => result should be UNCHANGED vs v15. Full pipeline, short budgets
where easy instances fully converge. Loads v15 (submission/) and v16 (archive/submissions/submission_v16/) separately."""
import json, sys, importlib.util
from contextlib import redirect_stdout
from io import StringIO
def fresh(subdir):
    for mod in ["myalgorithm","utils","baseline_greedy","cpsat_repair","_legacy_greedy"]:
        sys.modules.pop(mod, None)
    if subdir not in sys.path: sys.path.insert(0, subdir)
    spec=importlib.util.spec_from_file_location("myalgorithm", f"{subdir}/myalgorithm.py")
    m=importlib.util.module_from_spec(spec); sys.modules["myalgorithm"]=m; spec.loader.exec_module(m)
    import utils; return m, utils
def run(subdir, path, T):
    M,utils=fresh(subdir); prob=json.load(open(path))
    with redirect_stdout(StringIO()):
        sol=M.algorithm(prob,T); r=utils.check_feasibility(prob,sol)
    if subdir in sys.path: sys.path.remove(subdir)
    return r["feasible"], r["objective"]
for inst,d,T in [("1","instances",30),("5","instances",30),("3","instances",30),("13","instances",60)]:
    p=f"dev/{d}/prob_{inst}.json"
    f5,o5=run("submission",p,T); f6,o6=run("archive/submissions/submission_v16",p,T)
    tag="UNCHANGED" if abs(o6-o5)<1e-6 else f"{100*(o6-o5)/o5:+.2f}%"
    print(f"prob_{inst} @{T}s: v15 feas={f5} obj={o5:.0f} | v16 feas={f6} obj={o6:.0f} | {tag}")
