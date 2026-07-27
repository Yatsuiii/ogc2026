from __future__ import annotations

import json
import random
import importlib.util
from pathlib import Path

from decoder import OrderDecoder, edd_order, load_instance

ROOT = Path("/home/Yatsuiii/ogc2026")
_SPEC = importlib.util.spec_from_file_location(
    "stable_decoder_module", ROOT / "research" / "claude_decoder" / "decoder.py"
)
_MOD = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(_MOD)
StableDecoder = _MOD.OrderDecoder


def assignments_equal(a: dict, b: dict) -> bool:
    if a.keys() != b.keys():
        return False
    keys = ("bay_id", "x", "y", "orient_idx", "entry", "exit")
    return all(all(a[k][f] == b[k][f] for f in keys) for k in a)


def run(names=None, mutants_per_inst: int = 40):
    names = names or ["prob_26", "prob_27", "prob_38", "prob_39"]
    rng = random.Random(123)
    out = []
    for name in names:
        prob = load_instance(name)
        dec = OrderDecoder(prob)
        stable = StableDecoder(prob)
        order = edd_order(prob)

        st0, ck0, c0, _, _ = dec.decode(order, top_k=4)
        ss0, _, sc0, _, _ = stable.decode(order)
        sol0, rc0 = dec.check(st0)
        ssol0, src0 = stable.check(ss0)
        if not (assignments_equal(st0.assignments, ss0.assignments) and abs(c0 - sc0) < 1e-6
                and rc0["feasible"] and src0["feasible"] and rc0["objective"] == src0["objective"]):
            raise RuntimeError(f"baseline parity failed for {name}")

        mismatches = 0
        checked = 0
        for _ in range(mutants_per_inst):
            cand = list(order)
            mode = rng.randrange(4)
            n = len(cand)
            if mode == 0:
                i, j = sorted(rng.sample(range(n), 2))
                cand[i], cand[j] = cand[j], cand[i]
                first = i
            elif mode == 1:
                i = rng.randrange(n)
                j = rng.randrange(n)
                blk = cand.pop(i)
                cand.insert(j, blk)
                first = min(i, j)
            elif mode == 2:
                i = rng.randrange(n - 3)
                j = min(n - 1, i + rng.randint(2, 10))
                cand[i:j + 1] = reversed(cand[i:j + 1])
                first = i
            else:
                ln = rng.randint(2, min(6, n // 5 or 2))
                i = rng.randrange(n - ln + 1)
                seg = cand[i:i + ln]
                rest = cand[:i] + cand[i + ln:]
                j = rng.randrange(len(rest) + 1)
                cand = rest[:j] + seg + rest[j:]
                first = min(i, j)

            st, _, c, _, _ = dec.decode(cand, top_k=4, base_ckpts=ck0, resume_at=first)
            ss, _, sc, _, _ = stable.decode(cand)
            if not assignments_equal(st.assignments, ss.assignments) or abs(c - sc) > 1e-6:
                mismatches += 1
                break
            if checked < 5:
                _, rc = dec.check(st)
                if not rc["feasible"]:
                    mismatches += 1
                    break
                checked += 1
        out.append({"instance": name, "mutants": mutants_per_inst, "mismatches": mismatches})
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    run()
