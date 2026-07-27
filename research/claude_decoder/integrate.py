"""Stage-3 integration trial: ordering-search construct + the v107 settle stack.

Pipeline: search(construct_budget) -> reinsertion-engine polish -> monotone
settle loops (ejection/xbay/deep-room, order-keys preserved) -> fixed-layout CP
re-timing -- exactly the treatment v107 gives its access-arm winners, applied to
the ordering-search basin. Never anchored to any incumbent solution. Reports
the full trajectory against the instance's known references.

Usage: PYTHONHASHSEED=0 python3 integrate.py prob_27 [construct_s=150] [total_s=290] [seed=1]
"""

from __future__ import annotations

import sys
import time

from decoder import MODS, load_instance
from search import search

sys.path.insert(0, MODS)

import _access_graph as access  # noqa: E402
import cp_retime  # noqa: E402
import _v95_core as M  # noqa: E402
from utils import check_feasibility  # noqa: E402

REFS = {"prob_27": {"bg": 40_170_291, "v107_final": 33_981_925},
        "prob_38": {"bg": 66_133_038, "v107_final": 55_028_617},
        "prob_31": {"bg": 17_503_350, "v107_final": 11_020_292}}


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_27"
    construct_s = float(sys.argv[2]) if len(sys.argv) > 2 else 150.0
    total_s = float(sys.argv[3]) if len(sys.argv) > 3 else 290.0
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    t0 = time.monotonic()
    deadline = t0 + total_s
    prob = load_instance(name)

    best, rc = search(name, construct_s, seed)
    sol = {"operations": None}
    from decoder import OrderDecoder
    dec = OrderDecoder(prob)
    st, _, _, _, _ = dec.decode(best.order)
    sol, rc = dec.check(st)
    print(f"[integrate] construct: {rc['objective']:,.0f} "
          f"({time.monotonic() - t0:.0f}s)", flush=True)

    access._reset_order_state()
    polish_deadline = min(deadline - 60.0, time.monotonic() + 45.0)
    sol, rc = access._polish(prob, sol, polish_deadline)
    print(f"[integrate] polished: {rc['objective']:,.0f} "
          f"({time.monotonic() - t0:.0f}s)", flush=True)

    sol, rc = access.settle(prob, sol, deadline - 15.0)
    print(f"[integrate] settled: {rc['objective']:,.0f} "
          f"({time.monotonic() - t0:.0f}s)", flush=True)

    if rc["obj1"] > 0 and time.monotonic() < deadline - 6.0:
        try:
            assignments, _, _, _ = M._parse_solution(prob, sol)
            n = cp_retime.retime(prob, assignments, deadline - 1.0,
                                 per_bay_t=M._CP_RETIME_T)
            if n > 0:
                cand = {"operations": M._build_operations(assignments)}
                crc = check_feasibility(prob, cand)
                if crc["feasible"] and crc["objective"] < rc["objective"]:
                    sol, rc = cand, crc
        except Exception as exc:  # noqa: BLE001
            print(f"[integrate] retime failed: {exc}", flush=True)
    refs = REFS.get(name, {})
    line = (f"[integrate] FINAL {name}: {rc['objective']:,.0f} "
            f"feasible={rc['feasible']} wall={time.monotonic() - t0:.0f}s")
    for k, v in refs.items():
        line += f"  vs {k} {v:,.0f} ({(rc['objective'] / v - 1) * 100:+.1f}%)"
    print(line, flush=True)


if __name__ == "__main__":
    main()
