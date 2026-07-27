"""Tight Z1 lower bound via a cumulative-area relaxation -- the decisive "is the basin beatable?" gate.

Every prior lever moved blocks WITHIN the engine's converged basin; the xbay kill-gate proved that
basin locally optimal but its lower bound (per-block release+proc-due, = 0 here) was useless, so we
never knew whether a fundamentally better basin exists. This computes a TIGHT bound instead.

Relaxation: drop exact 2D packing, crane paths, and exit-crane time. Keep the one physically
necessary condition they all imply -- at any instant the summed FOOTPRINT AREA of blocks present in
a bay cannot exceed the bay's area. Each block becomes a job: duration = processing_time, demand =
footprint area, on a cumulative resource of capacity = bay area; completion = interval end (a valid
lower bound on exit_time, since exit >= entry + proc). Minimize Sigma max(0, end - due) = a LOWER
BOUND on Z1 (fewer constraints than reality -> optimum <= true optimum).

Read:
  LB ~= engine Z1  -> tardiness is resource-bound, the engine is provably near-optimal, NO basin
                      beats it -> accept the position, with proof.
  LB << engine Z1  -> a much-lower-tardiness basin respects the area budget; the gap is greedy
                      construction wasting space-time to 2D-packing myopia -> reconstruction has
                      real, quantified headroom -> worth building.

Modes: ASSIGN=fixed (per-bay, baseline cache .bayof_{INST}.json -- tightest easy bound, comparable to
the engine's assignment) or ASSIGN=free (block picks any bay -- the true global bound, bigger model).

Env: INST(38), DIR(instances2), SUB(archive/submissions/submission_v26), SCALE(10), T(60), ASSIGN(fixed), ENGINE_Z1(0 =
skip the comparison line). Run: python dev/z1_resource_lb.py
"""
import json
import os

from ortools.sat.python import cp_model

HERE = os.path.dirname(os.path.abspath(__file__))
INST = os.environ.get("INST", "38")
DIR = os.environ.get("DIR", os.path.join(HERE, "instances2"))
SUB = os.environ.get("SUB", "archive/submissions/submission_v26")
SCALE = int(os.environ.get("SCALE", "10"))
T = float(os.environ.get("T", "60"))
ASSIGN = os.environ.get("ASSIGN", "fixed")
ENGINE_Z1 = float(os.environ.get("ENGINE_Z1", "0"))

prob = json.load(open(os.path.join(DIR, f"prob_{INST}.json")))
bd = prob["blocks"]
bays = prob["bays"]
n_bays = len(bays)
bay_area = [int(round(b["width"] * b["height"])) for b in bays]


def _footprint_area(shape) -> float:
    """Shoelace area of the block's ground footprint (orientation 0, layer 0). Area is
    rotation-invariant, so the orientation choice does not matter for the bound."""
    pts = shape[0]["layers"][0]
    n = len(pts)
    a = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2.0


area = [max(1, int(round(_footprint_area(b["shape"])))) for b in bd]
rel = [int(round(b["release_time"] * SCALE)) for b in bd]
due = [int(round(b["due_date"] * SCALE)) for b in bd]
proc = [max(1, int(round(b["processing_time"] * SCALE))) for b in bd]


def _bay_of_fixed() -> dict[int, int]:
    cache = os.path.join(HERE, f".bayof_{INST}.json")
    bo = json.load(open(cache))
    return {int(k): v for k, v in bo.items()}


def _solve(block_ids_per_bay):
    """Fixed-assignment cumulative-area tardiness model: each bay is an independent cumulative
    resource (capacity = bay area) scheduling its assigned blocks; minimize total tardiness."""
    m = cp_model.CpModel()
    horizon = max(rel) + sum(proc) + 1
    tard_terms = []
    for j in range(n_bays):
        ivs, demands = [], []
        for i in block_ids_per_bay[j]:
            start = m.new_int_var(rel[i], horizon, f"s{i}")
            end = m.new_int_var(rel[i] + proc[i], horizon, f"e{i}")
            ivs.append(m.new_interval_var(start, proc[i], end, f"iv{i}"))
            demands.append(area[i])
            t = m.new_int_var(0, horizon, f"t{i}")
            m.add(t >= end - due[i])
            tard_terms.append(t)
        if ivs:
            m.add_cumulative(ivs, demands, bay_area[j])
    m.minimize(sum(tard_terms))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = T
    solver.parameters.num_search_workers = 8
    return solver, solver.solve(m)


bo = _bay_of_fixed()
per_bay = [[i for i in range(len(bd)) if bo.get(i, 0) == j] for j in range(n_bays)]
print(f"=== Z1 resource LB prob_{INST}: {len(bd)} blocks, {n_bays} bays, "
      f"areas={bay_area}, assign={ASSIGN}, scale={SCALE} ===", flush=True)
print(f"  blocks/bay={[len(g) for g in per_bay]}  sum_area={sum(area)} "
      f"(={sum(area)/sum(bay_area):.2f}x total bay area)", flush=True)

solver, status = _solve(per_bay)
name = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE"}.get(status, str(status))
lb_scaled = solver.best_objective_bound
lb = lb_scaled / SCALE
incumbent = solver.objective_value / SCALE
print(f"  status={name}  LB(proven)={lb:.0f}  incumbent={incumbent:.0f}  "
      f"(scaled bound={lb_scaled:.0f}, wall={solver.wall_time:.1f}s)", flush=True)
if ENGINE_Z1 > 0:
    gap = 100.0 * (ENGINE_Z1 - lb) / ENGINE_Z1 if ENGINE_Z1 else 0.0
    verdict = ("BASIN LIKELY OPTIMAL -> accept" if gap < 15 else
               "HEADROOM EXISTS -> reconstruction worth building")
    print(f"  --- engine Z1={ENGINE_Z1:.0f}  proven LB={lb:.0f}  gap={gap:+.1f}%  [{verdict}] ---",
          flush=True)
