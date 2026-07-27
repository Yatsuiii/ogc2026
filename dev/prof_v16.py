"""Re-profile the v16 engine (bbox cache active) to find the NEW hot path -- the v15 profile is
stale now that bounding_rect is memoized. Picks the real v17 target from current data."""
import json, os, sys, time, cProfile, pstats, io, importlib.util
from contextlib import redirect_stdout
from io import StringIO
sub="archive/submissions/submission_v16"; sys.path.insert(0, sub)
spec=importlib.util.spec_from_file_location("myalgorithm", f"{sub}/myalgorithm.py")
M=importlib.util.module_from_spec(spec); sys.modules["myalgorithm"]=M; spec.loader.exec_module(M)
import utils
from utils import Bay
prob=json.load(open("dev/instances2/prob_38.json"))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT=16
def go():
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
    with redirect_stdout(StringIO()):
        r0=utils.check_feasibility(prob,triv)
        M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],time.monotonic()+40)
pr=cProfile.Profile(); pr.enable(); go(); pr.disable()
s=io.StringIO(); ps=pstats.Stats(pr,stream=s); ps.sort_stats("tottime").print_stats(14)
print(s.getvalue())
