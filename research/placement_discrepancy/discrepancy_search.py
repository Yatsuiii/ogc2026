from __future__ import annotations

import json
import math
import os
import sys
import time

from decoder import OrderDecoder, edd_order, load_instance


def basin_signature(st, dec: OrderDecoder) -> tuple[int, int]:
    tardy = tuple(sorted(b for b, a in st.assignments.items() if a["exit"] > dec.blocks[b]["due_date"]))
    bays = tuple(st.assignments[b]["bay_id"] for b in range(dec.n))
    return (hash(tardy), hash(bays))


def critical_score(rec: dict) -> float:
    scarcity = 8.0 / max(1, rec["bay_count"]) + 6.0 / max(1, rec["fit_count"])
    exposure = rec["tardy_exposure"] / 1e6
    overlap = rec["overlap_pressure"] / 20.0
    workload = rec["workload"] / 50.0
    gap = rec["second_gap"] / 1e6
    return scarcity + exposure + overlap + workload + gap


def pick_critical(trace: list[dict], limit: int) -> list[dict]:
    cand = [r for r in trace if r["action_count"] >= 2]
    cand.sort(key=lambda r: (critical_score(r), r["second_gap"], r["tardy_exposure"]), reverse=True)
    return cand[:limit]


def rollout(dec: OrderDecoder, order, base_ckpts, base_resume_at: int, discrepancies: dict[int, int],
            top_k: int = 4, record_trace: bool = False):
    st, ck, cost, placed, trace = dec.decode(
        order, discrepancies=discrepancies, top_k=top_k, base_ckpts=base_ckpts,
        resume_at=base_resume_at, record_trace=record_trace
    )
    if cost == float("inf") or placed != dec.n:
        return None
    sol, rc = dec.check(st)
    if not rc["feasible"]:
        return None
    return {"state": st, "ckpts": ck, "cost": rc["objective"], "trace": trace, "sol": sol}


def run(name: str, budget_s: float = 60.0, depth_max: int = 2, critical_limit: int = 30,
        top_k: int = 4, beam: int = 12):
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    order = edd_order(prob)
    start = time.monotonic()

    greedy = rollout(dec, order, None, 0, {}, top_k=top_k, record_trace=True)
    if greedy is None:
        raise RuntimeError("greedy rollout infeasible")
    greedy_cost = greedy["cost"]
    critical = pick_critical(greedy["trace"], critical_limit)

    results = []
    signatures = {}

    depth1 = []
    for rec in critical:
        pos = rec["pos"]
        for alt_idx in range(1, min(top_k, rec["action_count"])):
            rr = rollout(dec, order, greedy["ckpts"], pos, {pos: alt_idx}, top_k=top_k, record_trace=False)
            if rr is None:
                continue
            sig = basin_signature(rr["state"], dec)
            signatures[sig] = signatures.get(sig, 0) + 1
            row = {
                "depth": 1,
                "point": pos,
                "block_id": rec["block_id"],
                "alt_idx": alt_idx,
                "objective": rr["cost"],
                "delta_vs_greedy": rr["cost"] - greedy_cost,
                "critical_score": critical_score(rec),
                "signature": [sig[0], sig[1]],
            }
            results.append(row)
            depth1.append((rr["cost"], pos, alt_idx, rr, row))
            if time.monotonic() - start > budget_s:
                break
        if time.monotonic() - start > budget_s:
            break

    depth1.sort(key=lambda x: x[0])
    frontier = depth1[:beam]

    if depth_max >= 2 and time.monotonic() - start <= budget_s:
        for _cost, pos1, alt1, base, _row in frontier:
            base_trace_roll = rollout(dec, order, base["ckpts"], pos1, {pos1: alt1}, top_k=top_k, record_trace=True)
            if base_trace_roll is None:
                continue
            local_critical = [r for r in pick_critical(base_trace_roll["trace"], critical_limit) if r["pos"] > pos1 and r["action_count"] >= 2]
            for rec2 in local_critical[: max(6, beam // 2)]:
                pos2 = rec2["pos"]
                for alt2 in range(1, min(top_k, rec2["action_count"])):
                    rr = rollout(dec, order, base_trace_roll["ckpts"], pos2, {pos1: alt1, pos2: alt2},
                                 top_k=top_k, record_trace=False)
                    if rr is None:
                        continue
                    sig = basin_signature(rr["state"], dec)
                    signatures[sig] = signatures.get(sig, 0) + 1
                    results.append({
                        "depth": 2,
                        "point1": pos1,
                        "alt1": alt1,
                        "point2": pos2,
                        "alt2": alt2,
                        "block_id1": order[pos1],
                        "block_id2": rec2["block_id"],
                        "objective": rr["cost"],
                        "delta_vs_greedy": rr["cost"] - greedy_cost,
                        "critical_score_1": critical_score(next(r for r in critical if r["pos"] == pos1)),
                        "critical_score_2": critical_score(rec2),
                        "signature": [sig[0], sig[1]],
                    })
                    if time.monotonic() - start > budget_s:
                        break
                if time.monotonic() - start > budget_s:
                    break
            if time.monotonic() - start > budget_s:
                break

    elapsed = time.monotonic() - start
    results.sort(key=lambda r: r["objective"])
    best = results[0]["objective"] if results else greedy_cost
    out = {
        "instance": name,
        "greedy_objective": greedy_cost,
        "elapsed_s": elapsed,
        "critical_points": len(critical),
        "rollouts": len(results),
        "evals_per_sec": len(results) / max(1e-6, elapsed),
        "resume": dec.cache_metrics(),
        "distinct_signatures": len(signatures),
        "best_objective": best,
        "best_delta_vs_greedy": best - greedy_cost,
        "critical_trace": critical,
        "results": results[:200],
    }
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"probe_{name}.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2)
    print(json.dumps({
        "instance": name,
        "greedy": greedy_cost,
        "best": best,
        "delta": best - greedy_cost,
        "rollouts": len(results),
        "eps": out["evals_per_sec"],
        "signatures": len(signatures),
    }, indent=2))


if __name__ == "__main__":
    nm = sys.argv[1] if len(sys.argv) > 1 else "prob_27"
    budget = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    run(nm, budget_s=budget)
