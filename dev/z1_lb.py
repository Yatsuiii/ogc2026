"""Decisive cheap test: how much of the converged base's Z1 is even REDUCIBLE?

Every block must exit >= release_time + processing_time (it can't leave before it is released and
processed). So sum_b max(0, release_b + proc_b - due_b) is a hard LOWER BOUND on total tardiness Z1
that NO solution -- cross-bay or otherwise -- can beat. If the converged base Z1 is already near this
bound, tardiness is intrinsic/irreducible and the whole tardiness lever (incl. cross-bay CP-SAT) is
capped. Pure arithmetic on the cached base; no solve.

Env: INST(38), ENGINE_T(300), DIR(instances2). Run: python dev/z1_lb.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "archive/submissions/submission_v16"))

import utils  # noqa: E402

INST = os.environ.get("INST", "38")
ENGINE_T = int(os.environ.get("ENGINE_T", "300"))
DIR = os.environ.get("DIR", "instances2")
prob = json.load(open(os.path.join(HERE, DIR, f"prob_{INST}.json")))
bd = prob["blocks"]
base = json.load(open(f"/tmp/ogc_xbase_{INST}_{ENGINE_T}.json"))
r = utils.check_feasibility(prob, base)

lb = sum(max(0, b["release_time"] + b["processing_time"] - b["due_date"]) for b in bd)
z1 = r["obj1"]
reducible = z1 - lb
pct = 100.0 * reducible / z1 if z1 > 0 else 0.0
n_tard = sum(1 for b in bd if b["release_time"] + b["processing_time"] > b["due_date"])
print(f"prob_{INST}: base Z1={z1:.0f}  intrinsic LB={lb}  "
      f"reducible gap={reducible:.0f} ({pct:.1f}% of Z1)   "
      f"[{n_tard}/{len(bd)} blocks intrinsically tardy]")
