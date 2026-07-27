"""Run the frozen construct+settle arm (unchanged, 40s construct / 300s total,
identical to the prob_22 validation) on every 100-block training instance, for the
corrected Stage-1 generalization test (fair witnesses: same size class as prob_22,
not size-mismatched prob_14/prob_29)."""

import json
import sys
import time

sys.path.insert(0, "research/pref_regret_beam")
import construct_and_settle as CS  # noqa: E402

INSTANCES = [
    ("prob_1", "dev/instances/prob_1.json"),
    ("prob_2", "dev/instances/prob_2.json"),
    ("prob_3", "dev/instances/prob_3.json"),
    ("prob_4", "dev/instances/prob_4.json"),
    ("prob_21", "dev/instances2/prob_21.json"),
    ("prob_23", "dev/instances2/prob_23.json"),
    ("prob_24", "dev/instances2/prob_24.json"),
    ("prob_25", "dev/instances2/prob_25.json"),
]

if __name__ == "__main__":
    results = {}
    for name, path in INSTANCES:
        print(f"\n=== {name} ({path}) ===", flush=True)
        t0 = time.monotonic()
        try:
            r = CS.run_combined(path, total_budget=300.0, construct_budget=40.0,
                               log=True)
            elapsed = time.monotonic() - t0
            print(f"{name}: raw={r['raw']} settled={r['settled']} "
                  f"final={r['final']} final_source unspecified "
                  f"total_elapsed={r['total_elapsed']:.1f}s "
                  f"construct_elapsed={r['construct_elapsed']:.1f}s", flush=True)
            results[name] = dict(feasible=True, final=r["final"],
                                total_elapsed=r["total_elapsed"],
                                construct_elapsed=r["construct_elapsed"])
        except RuntimeError as exc:
            elapsed = time.monotonic() - t0
            print(f"{name}: FAILED ({exc}) after {elapsed:.1f}s", flush=True)
            results[name] = dict(feasible=False, elapsed=elapsed)
    with open("research/generalization_check/100block_suite_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\n=== ALL DONE ===")
