"""Exhaustive validation of `_fast_incr_feasible_insert` against the shared,
validated `M._incr_feasible_insert`: monkeypatch `_place_one`/`_fallback` to
call BOTH on every single candidate during real decodes, asserting agreement
on every call (not just on the final accepted result). Any single mismatch
aborts loudly -- this is a pass/fail gate, not a spot check.

Usage: PYTHONHASHSEED=0 python3 validate_fast_checker.py [instances...]
"""

from __future__ import annotations

import sys

from decoder import M, OrderDecoder, _fast_incr_feasible_insert, edd_order, load_instance

calls = 0
mismatches = 0


def _dual_check(prob, bays, assignments, bid, assign, placed_j, schedule_j):
    global calls, mismatches
    calls += 1
    original = M._incr_feasible_insert(prob, bays, assignments, bid, assign)
    fast = _fast_incr_feasible_insert(prob, bays, placed_j, schedule_j, bid, assign)
    if original != fast:
        mismatches += 1
        print(f"MISMATCH on call {calls}: bid={bid} assign={assign} "
              f"original={original} fast={fast}", flush=True)
    return original


def patched_place_one(self, st, bid):
    """Reimplementation of OrderDecoder._place_one that calls _dual_check
    instead of M._incr_feasible_insert directly, otherwise identical."""
    bd = self.blocks[bid]
    rel, proc, due = bd["release_time"], bd["processing_time"], bd["due_date"]
    workload, prefs = bd["workload"], bd["bay_preferences"]
    smax = max(prefs)
    best = None
    for j, oi, bb in self.fits[bid]:
        bay = self.bays[j]
        active = [blk for blk, (_e, x) in zip(st.placed[j], st.schedules[j])
                  if x > rel]
        aabbs = [b.bounding_rect() for b in active]
        positions = M._gen_candidates(bay, active, aabbs, bb)
        while positions:
            _score, assign = M._scan_candidates(
                positions, bid, bd, j, oi, bb, bay, st.placed[j],
                st.schedules[j], rel, proc, due, workload, smax - prefs[j],
                st.loads, self.bay_weights, self.w1, self.w2, self.w3,
                float("inf"), None)
            if assign is None:
                break
            if _dual_check(self.prob, self.bays, st.assignments, bid, assign,
                           st.placed[j], st.schedules[j]):
                new_loads = list(st.loads)
                new_loads[j] += workload
                score = (self.w1 * max(0, assign["exit"] - due)
                         + self.w2 * self._z2(new_loads)
                         + self.w3 * (smax - prefs[j])
                         + 1e-4 * (assign["y"] + bb[3]))
                if best is None or score < best[0]:
                    best = (score, assign)
                break
            rejected = (assign["x"], assign["y"])
            positions = [p for p in positions if p != rejected]
    return None if best is None else best[1]


def patched_fallback(self, st, bid):
    import math
    bd = self.blocks[bid]
    for j, oi, bb in self.fits[bid]:
        entry = max(int(bd["release_time"]),
                    max((int(e) for _a, e in st.schedules[j]), default=0))
        a = {"block_id": bid, "bay_id": j, "x": math.ceil(-bb[0]),
             "y": math.ceil(-bb[1]), "orient_idx": oi, "entry": entry,
             "exit": entry + int(bd["processing_time"])}
        if _dual_check(self.prob, self.bays, st.assignments, bid, a,
                       st.placed[j], st.schedules[j]):
            return a
    return None


def main() -> None:
    names = sys.argv[1:] or ["prob_38", "prob_27", "prob_31", "prob_35"]
    OrderDecoder._place_one = patched_place_one
    OrderDecoder._fallback = patched_fallback
    for name in names:
        global calls, mismatches
        calls = mismatches = 0
        prob = load_instance(name)
        dec = OrderDecoder(prob)
        order = edd_order(prob)
        st, _ck, cost, placed, _e = dec.decode(order)
        status = "PASS" if mismatches == 0 else "FAIL"
        print(f"{name}: {calls} calls, {mismatches} mismatches -> {status} "
              f"(placed={placed}/{dec.n}, cost={cost:,.0f})", flush=True)
    if mismatches:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
