"""Diagnose prob_38 @120s full pipeline: how much time does the BASELINE eat vs the ENGINE?
If baseline overruns (engine starved), the full-pipeline +10.4% is a laptop artifact and the
engine-level speedup win is server-only. Prints the phase markers myalgorithm emits."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "submission"))
import myalgorithm as M
prob=json.load(open("dev/instances2/prob_38.json"))
M.algorithm(prob, 120.0)   # let stdout through to see [Alg] phase markers + elapsed
