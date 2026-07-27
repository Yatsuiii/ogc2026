"""Stage-1 verification: (a) prefix-resume EXACTNESS -- decode(resume) must
reproduce the fresh decode bit-for-bit; (b) throughput under three mutation
regimes (uniform swaps, tail-biased swaps, both with per-position envelope
pruning), reported as evals/s and speedup vs the pipeline's full greedy
reconstruction and vs the decoder's own full decode.

Usage: PYTHONHASHSEED=0 python3 stage1_test.py prob_27 [n_evals=200]
"""

from __future__ import annotations

import random
import sys
import time

from decoder import OrderDecoder, edd_order, load_instance

BG_RECONSTRUCT_S = {"prob_27": 3.4, "prob_38": 17.7, "prob_31": 7.1,
                    "prob_26": 2.3}


def assignments_equal(a: dict, b: dict) -> bool:
    if a.keys() != b.keys():
        return False
    keys = ("bay_id", "x", "y", "orient_idx", "entry", "exit")
    return all(all(a[k][f] == b[k][f] for f in keys) for k in a)


def run_stream(dec, base_order, base_ck, base_cost, base_env, n_evals,
               tail_bias: bool, use_env: bool, rng):
    n = dec.n
    t0 = time.monotonic()
    aborted = completed = improving = 0
    for _ in range(n_evals):
        if tail_bias:
            i = rng.randint(n // 2, n - 2)
            j = rng.randint(i + 1, n - 1)
        else:
            i, j = sorted(rng.sample(range(n), 2))
        order = list(base_order)
        order[i], order[j] = order[j], order[i]
        _st, _ck, cost, _placed, _e = dec.decode(
            order, abort_above=base_cost, base_ckpts=base_ck, resume_at=i,
            envelope=base_env if use_env else None, env_slack=0.05)
        if cost == float("inf"):
            aborted += 1
        else:
            completed += 1
            if cost < base_cost - 1e-6:
                improving += 1
    dt = time.monotonic() - t0
    return dt, aborted, completed, improving


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "prob_27"
    n_evals = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    prob = load_instance(name)
    dec = OrderDecoder(prob)
    base_order = edd_order(prob)
    n = dec.n
    rng = random.Random(7)

    t0 = time.monotonic()
    base_st, base_ck, base_cost, _p, base_env = dec.decode(
        base_order, record_envelope=True)
    t_full = time.monotonic() - t0
    print(f"{name}: n={n} full decode {t_full * 1000:.0f}ms "
          f"internal={base_cost:,.0f}")

    mismatches = 0
    for _ in range(20):
        i, j = sorted(rng.sample(range(n), 2))
        order = list(base_order)
        order[i], order[j] = order[j], order[i]
        st_fresh, _, c_fresh, _, _ = dec.decode(order)
        st_res, _, c_res, _, _ = dec.decode(order, base_ckpts=base_ck,
                                            resume_at=i)
        if not assignments_equal(st_fresh.assignments, st_res.assignments) \
                or abs(c_fresh - c_res) > 1e-6:
            mismatches += 1
    print(f"exactness: {20 - mismatches}/20 resumed mutants byte-identical")

    bg_s = BG_RECONSTRUCT_S.get(name)
    for label, tail, env in (("uniform", False, False),
                             ("uniform+envelope", False, True),
                             ("tail+envelope", True, True)):
        dt, ab, comp, imp = run_stream(dec, base_order, base_ck, base_cost,
                                       base_env, n_evals, tail, env,
                                       random.Random(11))
        rate = n_evals / dt
        line = (f"{label:18} {rate:6.1f} evals/s ({dt / n_evals * 1000:5.1f}ms/eval, "
                f"abort {ab}, complete {comp}, improving {imp})  "
                f"x{t_full / (dt / n_evals):.1f} own-full")
        if bg_s:
            line += f"  x{bg_s / (dt / n_evals):.0f} vs bg"
        print(line)


if __name__ == "__main__":
    main()
