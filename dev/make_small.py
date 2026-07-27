"""Build small P2-analog instances by subsampling a roomy Z1=0 dev instance.

Purpose: full_cpsat (whole-instance exact CP-SAT) has never been validated because
every dev instance is >=100 blocks. Hidden P2's 60-team plateau at exactly 31,368
implies a findable discrete optimum on a small instance; this creates local stand-ins
so the mechanism (pipeline plateaus above the partition optimum, exact solve breaks
through) can be observed rather than assumed.
"""
import json
import random
import sys


def subsample(src_path: str, n_keep: int, seed: int, out_path: str) -> None:
    prob = json.load(open(src_path))
    rng = random.Random(seed)
    idx = sorted(rng.sample(range(len(prob["blocks"])), n_keep))
    out = {
        "name": f"{prob.get('name', 'sub')}_n{n_keep}_s{seed}",
        "bays": prob["bays"],
        "blocks": [prob["blocks"][i] for i in idx],
        "weights": prob["weights"],
    }
    json.dump(out, open(out_path, "w"))
    print(f"wrote {out_path}: {n_keep} blocks, {len(prob['bays'])} bays, "
          f"weights {prob['weights']}")


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "dev/instances/prob_2.json"
    for n, seed in [(40, 1), (60, 1), (80, 1)]:
        subsample(src, n, seed, f"dev/small_n{n}.json")
