"""
End-to-end proof: iterative tardiness-first reinsertion gated by the
incremental feasibility checker. Measures real objective recovery vs baseline
and throughput (moves/sec). This is the core engine of the new approach in
minimal form.
"""
import sys, json, time
sys.path.insert(0, '/home/Yatsuiii/ogc2026/submission')
import myalgorithm as ma
import baseline_greedy as bg
from utils import Bay, check_feasibility
import io, contextlib
from incr_validate import incr_feasible_insert


def engine(inst, base_budget, improve_budget):
    prob = json.load(open(f'/home/Yatsuiii/ogc2026/dev/instances/{inst}'))
    with contextlib.redirect_stdout(io.StringIO()):
        sol = bg.greedyalgorithm(prob, base_budget)
    r0 = check_feasibility(prob, sol)
    if not r0['feasible']:
        print(f'{inst}: baseline infeasible at {base_budget}s'); return
    blocks_data = prob['blocks']
    bays = [Bay.from_dict(d, i) for i, d in enumerate(prob['bays'])]
    bw = ma._bay_weights(prob['bays'])
    w1, w2, w3 = (prob['weights'][k] for k in ('w1', 'w2', 'w3'))

    a, bp, bs, bl = ma._parse_solution(prob, sol)
    best_obj = r0['objective']
    attempts = accepts = 0
    t0 = time.time()
    for _pass in range(50):
        prio = sorted(a.items(),
                      key=lambda kv: -(w1 * max(0, kv[1]['exit'] - blocks_data[kv[0]]['due_date'])
                                       + w3 * (max(blocks_data[kv[0]]['bay_preferences'])
                                               - blocks_data[kv[0]]['bay_preferences'][kv[1]['bay_id']])))
        round_acc = 0
        for bid, _ in prio:
            if time.time() - t0 > improve_budget:
                break
            old = ma._remove_block(bid, a, bp, bs, bl, blocks_data)
            new = ma._try_place_block(bid, prob, bays, bp, bs, bl, bw, w1, w2, w3)
            attempts += 1
            if new is None:
                ma._insert_block(old, bp, bs, bl, blocks_data, a)
                continue
            # forward-impact gate via incremental checker (a currently lacks bid)
            ok = incr_feasible_insert(prob, bays, a, bid, new)
            if not ok:
                ma._insert_block(old, bp, bs, bl, blocks_data, a)
                continue
            ma._insert_block(new, bp, bs, bl, blocks_data, a)
            newobj = ma._compute_objective_approx(prob, a, bl, bw)
            if newobj < best_obj - 1e-6:
                best_obj = newobj; accepts += 1; round_acc += 1
            else:
                ma._remove_block(bid, a, bp, bs, bl, blocks_data)
                ma._insert_block(old, bp, bs, bl, blocks_data, a)
        if time.time() - t0 > improve_budget or round_acc == 0:
            break
    elapsed = time.time() - t0
    final = {'operations': ma._build_operations(a)}
    rf = check_feasibility(prob, final)
    status = 'FEASIBLE' if rf['feasible'] else f'!!INFEASIBLE stage={rf.get("stage")}'
    fo = rf['objective'] if rf['feasible'] else None
    imp = 100 * (r0['objective'] - fo) / r0['objective'] if fo else 0
    print(f'{inst:13s} base({base_budget}s)={r0["objective"]:>12.0f} Z1={r0["obj1"]:>5.0f}  '
          f'-> engine(+{improve_budget}s)={fo if fo is None else f"{fo:>12.0f}"} Z1={rf.get("obj1")}  '
          f'imp={imp:5.1f}%  {status}  | attempts={attempts} accepts={accepts} '
          f'rate={attempts/elapsed:.0f}/s')


if __name__ == '__main__':
    engine('prob_4.json', 25, 20)
    engine('prob_11.json', 60, 40)
    engine('prob_17.json', 90, 60)
