"""Profile ONE representative process while its real BATCH=8 batch-mates run
concurrently, to get a CPU-time breakdown under the same contention full40.py uses.

Usage:
  PYTHONHASHSEED=0 python3 dev/profile_contention.py <sub_dir> <target_prob_num> <T>

Spawns the target's actual full40 batch-mates (7 other instances) as filler
subprocesses, then cProfiles the target instance's `myalgorithm.algorithm` call in
this process for the same T seconds. Writes a .pstats file and prints the top
cumulative/tottime entries.
"""
import cProfile
import io
import json
import os
import pstats
import subprocess
import sys
import time

ROOT = "/home/Yatsuiii/ogc2026"


def batch_of(n: int) -> list[int]:
    b0 = ((n - 1) // 8) * 8
    return list(range(b0 + 1, b0 + 9))


def inst_path(n: int) -> str:
    sub = "dev/instances" if n <= 20 else "dev/instances2"
    return os.path.join(ROOT, sub, f"prob_{n}.json")


def main():
    sub_dir, target_n, T = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    batch = batch_of(target_n)
    fillers = [n for n in batch if n != target_n]

    print(f"Target: prob_{target_n}; batch-mates (filler load): {fillers}; T={T}s")

    runner = os.path.join(ROOT, "dev", "_full40_runner.py")
    procs = []
    for n in fillers:
        p = subprocess.Popen(
            [sys.executable, runner, sub_dir, inst_path(n), str(T)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT)
        procs.append(p)

    time.sleep(0.5)  # let fillers start importing/warming before the profiled run begins

    sys.path.insert(0, os.path.abspath(sub_dir))
    import _v95_core as core  # noqa: E402
    from utils import check_feasibility  # noqa: E402
    prob = json.load(open(inst_path(target_n)))

    pr = cProfile.Profile()
    t0 = time.monotonic()
    pr.enable()
    sol = core.algorithm(prob, T, None, None)
    pr.disable()
    elapsed = time.monotonic() - t0

    rc = check_feasibility(prob, sol)
    print(f"Target prob_{target_n}: feasible={rc['feasible']} obj={rc.get('objective')} "
          f"elapsed={elapsed:.1f}s (under contention)")

    for p in procs:
        p.wait()

    out_pstats = os.path.join(ROOT, "dev", f"profile_contention_p{target_n}.pstats")
    pr.dump_stats(out_pstats)

    s = io.StringIO()
    ps = pstats.Stats(pr, stream=s).sort_stats("tottime")
    ps.print_stats(30)
    print(s.getvalue())

    print("--- cumulative ---")
    s2 = io.StringIO()
    ps2 = pstats.Stats(pr, stream=s2).sort_stats("cumulative")
    ps2.print_stats(20)
    print(s2.getvalue())

    print(f"pstats written: {out_pstats}")


if __name__ == "__main__":
    main()
