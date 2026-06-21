"""Profile where the engine spends time on prob_38 (cap16, 45s). Find the hot path to
optimize WITHOUT changing placement quality. Reports top functions by cumulative + total time."""
import json, os, sys, time, cProfile, pstats, io
from contextlib import redirect_stdout
from io import StringIO
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M, utils
from utils import Bay, check_feasibility

prob=json.load(open(os.path.join(os.path.dirname(__file__),"instances2","prob_38.json")))
bd=prob["blocks"]; w=prob["weights"]; bw=M._bay_weights(prob["bays"])
bays=[Bay.from_dict(x,i) for i,x in enumerate(prob["bays"])]
M._MAX_CANDIDATES_PER_ORIENT=16

def go():
    triv=M._trivial_feasible(prob); a,bp,bs,bl=M._parse_solution(prob,triv)
    with redirect_stdout(StringIO()):
        r0=check_feasibility(prob,triv)
        M._reinsertion_engine(prob,bays,bd,bw,w["w1"],w["w2"],w["w3"],a,bp,bs,bl,r0["objective"],time.monotonic()+45)

pr=cProfile.Profile(); pr.enable(); go(); pr.disable()
s=io.StringIO(); ps=pstats.Stats(pr,stream=s)
print("=== TOP BY CUMULATIVE TIME ==="); ps.sort_stats("cumulative").print_stats(18)
print("=== TOP BY TOTAL (self) TIME ==="); ps.sort_stats("tottime").print_stats(18)
print(s.getvalue())
