"""Temporal-congestion bay-assignment MIP + isolated A/B vs free-search.

Thesis: the naive balanced assignment (_balanced_bay_of) balances TIME-BLIND
cumulative area, so two big blocks that want the same bay at the same instant can
land together and collide. This MIP balances RELATIVE area utilization AT EACH
TIME BUCKET -- min-max peak per-bay utilization over the earliest-presence profile
-- the physically-right proxy for the co-presence congestion that forces tardiness.

Model (CP-SAT, ports to the grader env; swap to Gurobi/Xpress for more power):
  x[i,b] in {0,1}, one bay per block, x[i,b]=0 if i does not fit bay b (any orient).
  Bays differ in area a lot, so the load coefficient is RELATIVE:
  c[i,b] = round(1000 * footprint_area_i / bay_area_b)  (per-mille utilization).
  For every bay b and every elementary time interval of the presence profile:
  sum_{i present} c[i,b] x[i,b] <= Z.   Minimize Z (the peak forced utilization).

A/B (isolated, equal engine budget, all real-check feasible):
  FREE  = baseline greedy start -> engine    (the incumbent a keep-best seed must beat)
  BAL   = _balanced_bay_of seed -> engine    (current v29 assignment restart)
  CONG  = congestion MIP seed   -> engine    (this module)
Ships only if CONG < FREE on the dense set (else keep-best would never adopt it).
"""
import contextlib
import io
import os
import sys
import time

from ortools.sat.python import cp_model

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
sys.path.insert(0, os.path.join(_HERE, "..", "archive/submissions/submission_v29"))

from ogc_lib import load, poly_area  # noqa: E402

with contextlib.redirect_stdout(io.StringIO()):
    import myalgorithm as M  # patches bg geometry + slot search to the fast C path
bg = M.bg
Bay = M.Bay
check_feasibility = M.check_feasibility


def _footprint_area(bd):
    """Rotation-invariant footprint area (base layer, orient 0)."""
    return poly_area(bd["shape"][0]["layers"][0])


def _fits(bd, bay_w, bay_h):
    """True if the block fits bay (w,h) in some orientation (bbox test)."""
    for oi in range(8):
        x0, y0, x1, y1 = bg._block_bbox(bd, oi)
        if (x1 - x0) <= bay_w + 1e-6 and (y1 - y0) <= bay_h + 1e-6:
            return True
    return False


def _presence(bd, mode):
    """[start, end) interval where the block demands bay area."""
    r, p, d = bd["release_time"], bd["processing_time"], bd["due_date"]
    if mode == "mandatory":
        lo, hi = max(r, d - p), min(d, r + p)
        return (lo, hi) if lo < hi else (r, r + p)  # fall back to earliest if empty
    return r, r + p  # earliest-presence: enters ASAP


def _congestion_inputs(prob_info, mode):
    """Per-block fit mask, per-mille load coefficient per bay, and presence interval."""
    blocks_data = prob_info["blocks"]
    bays_data = prob_info["bays"]
    n_blk, n_bays = len(blocks_data), len(bays_data)
    bay_area = [bd["width"] * bd["height"] for bd in bays_data]
    fits = [[_fits(blocks_data[i], bays_data[b]["width"], bays_data[b]["height"])
             for b in range(n_bays)] for i in range(n_blk)]
    for i in range(n_blk):
        if not any(fits[i]):
            fits[i] = [True] * n_bays  # never make the model infeasible
    area = [_footprint_area(blocks_data[i]) for i in range(n_blk)]
    coef = [[max(1, round(1000.0 * area[i] / bay_area[b])) for b in range(n_bays)]
            for i in range(n_blk)]
    pres = [_presence(blocks_data[i], mode) for i in range(n_blk)]
    return fits, coef, pres, n_blk, n_bays


def _elementary_loads(pres, n_blk):
    """Yield the present block-id set on each elementary interval of the presence
    profile. Load is piecewise-constant, so one constraint per interval suffices."""
    events = sorted({t for iv in pres for t in iv})
    for s in range(len(events) - 1):
        t0 = events[s]
        present = [i for i in range(n_blk) if pres[i][0] <= t0 < pres[i][1]]
        if present:
            yield present


def congestion_bay_of(prob_info, tl=15.0, mode="earliest"):
    """Min-max temporal-congestion assignment. Returns ({block_id: bay_id}, peak)."""
    fits, coef, pres, n_blk, n_bays = _congestion_inputs(prob_info, mode)
    m = cp_model.CpModel()
    x = {(i, b): m.NewBoolVar(f"x{i}_{b}")
         for i in range(n_blk) for b in range(n_bays) if fits[i][b]}
    for i in range(n_blk):
        m.Add(sum(x[i, b] for b in range(n_bays) if fits[i][b]) == 1)
    Z = m.NewIntVar(0, 1000 * n_blk, "Z")
    for present in _elementary_loads(pres, n_blk):
        for b in range(n_bays):
            terms = [coef[i][b] * x[i, b] for i in present if fits[i][b]]
            if terms:
                m.Add(sum(terms) <= Z)
    m.Minimize(Z)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = tl
    s.parameters.num_search_workers = 8
    if s.Solve(m) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, None
    bay_of = {i: next(b for b in range(n_bays) if fits[i][b] and s.Value(x[i, b]))
              for i in range(n_blk)}
    return bay_of, int(s.Value(Z))


def _setup(prob_info):
    w1 = prob_info["weights"]["w1"]
    w2 = prob_info["weights"]["w2"]
    w3 = prob_info["weights"]["w3"]
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob_info["bays"])]
    return w1, w2, w3, bays, M._bay_weights(prob_info["bays"])


def _engine_from_state(prob_info, bays, bd, bw, w1, w2, w3, state, budget):
    """Run repair+engine on a start state for `budget` seconds; return (Z1, feasible)."""
    if state is None:
        return None, False
    out = M._restart_candidate(prob_info, bays, bd, bw, w1, w2, w3, state,
                               time.monotonic() + budget)
    if out is None:
        return None, False
    sol, _ = out
    with contextlib.redirect_stdout(io.StringIO()):
        r = check_feasibility(prob_info, sol)
    return (r["obj1"] if r["feasible"] else None), r["feasible"]


def run(name, budget=60.0, mip_tl=15.0, mode="earliest"):
    prob = load(name)
    w1, w2, w3, bays, bw = _setup(prob)
    bd = prob["blocks"]

    # FREE: baseline greedy assignment -> engine
    with contextlib.redirect_stdout(io.StringIO()):
        base = bg.greedyalgorithm(prob, 15.0)
    state_free = M._parse_solution(prob, base)
    z_free, f_free = _engine_from_state(prob, bays, bd, bw, w1, w2, w3, state_free, budget)

    # BAL: naive balanced seed -> engine
    bal = M._balanced_bay_of(bd, len(bays))
    st_bal = M._assignment_start(prob, bays, bd, bw, w1, w2, w3, bal,
                                 time.monotonic() + 30.0)
    z_bal, f_bal = _engine_from_state(prob, bays, bd, bw, w1, w2, w3, st_bal, budget)

    # CONG: temporal-congestion MIP seed -> engine
    t0 = time.monotonic()
    cong, zpk = congestion_bay_of(prob, tl=mip_tl, mode=mode)
    mip_s = time.monotonic() - t0
    st_cong = (M._assignment_start(prob, bays, bd, bw, w1, w2, w3, cong,
                                   time.monotonic() + 30.0) if cong else None)
    z_cong, f_cong = _engine_from_state(prob, bays, bd, bw, w1, w2, w3, st_cong, budget)

    def pct(z):
        return f"{(z - z_free) / z_free * 100:+.1f}%" if (z and z_free) else "  -  "
    print(f"{name:9s} FREE={z_free}({f_free})  "
          f"BAL={z_bal}({f_bal},{pct(z_bal)})  "
          f"CONG={z_cong}({f_cong},{pct(z_cong)})  "
          f"[mip {mip_s:.1f}s peak={zpk} mode={mode}]")
    return z_free, z_bal, z_cong


if __name__ == "__main__":
    names = sys.argv[1].split(",") if len(sys.argv) > 1 else ["prob_38"]
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    mode = sys.argv[3] if len(sys.argv) > 3 else "earliest"
    for nm in names:
        run(nm, budget=budget, mode=mode)
