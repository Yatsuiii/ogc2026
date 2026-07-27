from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path("/home/Yatsuiii/ogc2026")
HERE = ROOT / "research" / "placement_discrepancy"
CANON = ROOT / "research" / "dense_order_meta" / "canonical_v110"

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(CANON) not in sys.path:
    sys.path.insert(0, str(CANON))

from decoder import OrderDecoder, edd_order, load_instance  # noqa: E402
import _access_graph as access  # noqa: E402
import _v95_core as M  # noqa: E402
import cp_retime  # noqa: E402
from utils import check_feasibility  # noqa: E402


REFS = {
    "prob_27": 34_005_305,
    "prob_38": 55_028_617,
}


def _reset_canonical_state() -> None:
    M._blk_memo.clear()
    M._base_packs.clear()
    M._order_keys.clear()
    access._reset_order_state()


def _load_probe(name: str) -> dict:
    with open(HERE / f"probe_{name}.json") as fh:
        return json.load(fh)


def _elite_rows(probe: dict, top_n: int = 8) -> list[dict]:
    picked = []
    seen = set()
    for row in probe["results"]:
        sig = tuple(row["signature"])
        if sig in seen:
            continue
        seen.add(sig)
        picked.append(row)
        if len(picked) >= top_n:
            break
    return picked


def _discrepancies_from_row(row: dict) -> dict[int, int]:
    if row["depth"] == 1:
        return {int(row["point"]): int(row["alt_idx"])}
    return {int(row["point1"]): int(row["alt1"]), int(row["point2"]): int(row["alt2"])}


def _reconstruct_candidate(name: str, discrepancies: dict[int, int] | None):
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    order = edd_order(prob)
    st, ck, _cost, placed, trace = dec.decode(
        order,
        discrepancies=discrepancies or {},
        top_k=4,
        record_trace=False,
    )
    if placed != dec.n:
        raise RuntimeError(f"incomplete reconstruction for {name}: placed={placed}/{dec.n}")
    sol, rc = dec.check(st)
    return prob, dec, order, sol, rc, st


def _keep_best(cur_sol: dict, cur_rc: dict, cand_sol: dict, cand_rc: dict):
    if cand_rc["feasible"] and cand_rc["objective"] < cur_rc["objective"] - 1e-6:
        return cand_sol, cand_rc, True
    return cur_sol, cur_rc, False


def _run_pipeline(prob: dict, raw_sol: dict, raw_rc: dict) -> dict:
    t0 = time.monotonic()
    rec = {
        "raw": raw_rc["objective"],
        "polished": raw_rc["objective"],
        "settled": raw_rc["objective"],
        "retimed": raw_rc["objective"],
        "final": raw_rc["objective"],
        "stage_adoptions": [],
    }

    best_sol = raw_sol
    best_rc = raw_rc

    _reset_canonical_state()
    polish_deadline = time.monotonic() + 45.0
    cand_sol, cand_rc = access._polish(prob, best_sol, polish_deadline)
    best_sol, best_rc, adopted = _keep_best(best_sol, best_rc, cand_sol, cand_rc)
    rec["polished"] = best_rc["objective"]
    if adopted:
        rec["stage_adoptions"].append("polish")

    _reset_canonical_state()
    settle_deadline = time.monotonic() + 120.0
    cand_sol, cand_rc = access.settle(prob, best_sol, settle_deadline)
    best_sol, best_rc, adopted = _keep_best(best_sol, best_rc, cand_sol, cand_rc)
    rec["settled"] = best_rc["objective"]
    if adopted:
        rec["stage_adoptions"].append("settle")

    _reset_canonical_state()
    if best_rc["obj1"] > 0:
        assignments, _placed, _sched, _loads = M._parse_solution(prob, best_sol)
        moved = cp_retime.retime(prob, assignments, time.monotonic() + 30.0, per_bay_t=M._CP_RETIME_T)
        cand_sol = {"operations": M._build_operations(assignments)}
        cand_rc = check_feasibility(prob, cand_sol)
        if moved > 0:
            best_sol, best_rc, adopted = _keep_best(best_sol, best_rc, cand_sol, cand_rc)
            if adopted:
                rec["stage_adoptions"].append("retime")
    rec["retimed"] = best_rc["objective"]
    rec["final"] = best_rc["objective"]
    rec["elapsed_s"] = time.monotonic() - t0
    return {"sol": best_sol, "rc": best_rc, "rec": rec}


def evaluate_instance(name: str) -> dict:
    probe = _load_probe(name)
    rows = _elite_rows(probe, top_n=8)
    results = []
    out_path = HERE / f"settled_elites_{name}.json"

    # greedy control
    print(f"[settle] {name} candidate 1/9 greedy_control", flush=True)
    prob, dec, order, raw_sol, raw_rc, _st = _reconstruct_candidate(name, None)
    pipe = _run_pipeline(prob, raw_sol, raw_rc)
    results.append({
        "label": "greedy_control",
        "depth": 0,
        "signature": None,
        "discrepancies": {},
        "raw": raw_rc["objective"],
        **pipe["rec"],
        "delta_vs_v110": pipe["rec"]["final"] - REFS[name],
    })
    with open(out_path, "w") as fh:
        json.dump({"instance": name, "reference_v110": REFS[name], "results": results}, fh, indent=2)
    print(json.dumps({
        "instance": name,
        "label": "greedy_control",
        "raw": raw_rc["objective"],
        "final": pipe["rec"]["final"],
        "delta_vs_v110": pipe["rec"]["final"] - REFS[name],
        "elapsed_s": pipe["rec"]["elapsed_s"],
    }, indent=2), flush=True)

    for idx, row in enumerate(rows, 1):
        print(f"[settle] {name} candidate {idx+1}/9 elite_{idx}", flush=True)
        discrepancies = _discrepancies_from_row(row)
        prob, dec, order, raw_sol, raw_rc, _st = _reconstruct_candidate(name, discrepancies)
        pipe = _run_pipeline(prob, raw_sol, raw_rc)
        results.append({
            "label": f"elite_{idx}",
            "depth": row["depth"],
            "signature": row["signature"],
            "discrepancies": discrepancies,
            "source_row": row,
            "raw": raw_rc["objective"],
            **pipe["rec"],
            "delta_vs_v110": pipe["rec"]["final"] - REFS[name],
        })
        with open(out_path, "w") as fh:
            json.dump({"instance": name, "reference_v110": REFS[name], "results": results}, fh, indent=2)
        print(json.dumps({
            "instance": name,
            "label": f"elite_{idx}",
            "raw": raw_rc["objective"],
            "final": pipe["rec"]["final"],
            "delta_vs_v110": pipe["rec"]["final"] - REFS[name],
            "elapsed_s": pipe["rec"]["elapsed_s"],
            "discrepancies": discrepancies,
        }, indent=2), flush=True)

    results.sort(key=lambda r: r["final"])
    out = {
        "instance": name,
        "reference_v110": REFS[name],
        "results": results,
        "best_final": results[0]["final"],
        "best_delta_vs_v110": results[0]["final"] - REFS[name],
    }
    with open(out_path, "w") as fh:
        json.dump(out, fh, indent=2)
    return out


def main(argv: list[str]) -> None:
    names = argv[1:] or ["prob_27", "prob_38"]
    outs = []
    for name in names:
        t0 = time.monotonic()
        out = evaluate_instance(name)
        outs.append({
            "instance": name,
            "reference_v110": out["reference_v110"],
            "best_final": out["best_final"],
            "best_delta_vs_v110": out["best_delta_vs_v110"],
            "wall_s": time.monotonic() - t0,
        })
        print(json.dumps(outs[-1], indent=2), flush=True)
    with open(HERE / "settled_elites_summary.json", "w") as fh:
        json.dump(outs, fh, indent=2)


if __name__ == "__main__":
    main(sys.argv)
