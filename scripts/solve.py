#!/usr/bin/env python3
"""solve.py — CLI entry point for the shipyard solver.

Usage:
  python scripts/solve.py --generate 20 --mode 2d --time-limit 30
  python scripts/solve.py --generate 50 --mode 2d --time-limit 60 --lns
  python scripts/solve.py --input instance.json --time-limit 60 --lns
"""
import argparse
import time

from solver.generator import generate_instance
from solver.heuristics import GreedyBL
from solver.cpsat_model import CPSATModel
from solver.lns import LNSSolver
from solver.objective import MinBoundingArea, MinMakespan
from solver.visualizer import save_solution


def main():
    parser = argparse.ArgumentParser(description="OGC 2026 shipyard solver")
    parser.add_argument("--generate", type=int, metavar="N",
                        help="generate synthetic instance with N blocks")
    parser.add_argument("--input", type=str, help="JSON instance file (fill in June 15)")
    parser.add_argument("--mode", choices=["2d", "3d"], default="2d")
    parser.add_argument("--objective", choices=["makespan", "area"], default="area")
    parser.add_argument("--time-limit", type=float, default=30.0)
    parser.add_argument("--lns", action="store_true", help="run LNS after CP-SAT")
    parser.add_argument("--lns-iters", type=int, default=50)
    parser.add_argument("--destroy-rate", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--vis", action="store_true", help="save solution.png")
    args = parser.parse_args()

    if args.input:
        raise NotImplementedError("--input: fill in loader.py on June 15")

    if args.generate is None:
        parser.error("must provide --generate N or --input FILE")

    instance = generate_instance(
        n_blocks=args.generate,
        seed=args.seed,
        mode=args.mode,
    )
    print(f"instance: {len(instance.blocks)} blocks, "
          f"{instance.container.width}x{instance.container.height} container, "
          f"mode={args.mode}")

    obj = MinMakespan() if args.objective == "makespan" else MinBoundingArea()

    # Greedy baseline
    t0 = time.perf_counter()
    greedy_sol = GreedyBL().solve(instance, obj)
    greedy_time = time.perf_counter() - t0
    print(f"greedy:  obj={greedy_sol.objective_value:.1f}  "
          f"placed={len(greedy_sol.placements)}/{len(instance.blocks)}  "
          f"time={greedy_time:.3f}s")

    # CP-SAT
    t0 = time.perf_counter()
    cpsat_sol = CPSATModel(instance, obj).solve(
        time_limit_s=args.time_limit, hint=greedy_sol
    )
    cpsat_time = time.perf_counter() - t0
    print(f"cp-sat:  obj={cpsat_sol.objective_value:.1f}  "
          f"placed={len(cpsat_sol.placements)}/{len(instance.blocks)}  "
          f"time={cpsat_time:.3f}s")

    final_sol = cpsat_sol

    if args.lns and cpsat_sol.placements:
        t0 = time.perf_counter()
        lns = LNSSolver(
            objective=obj,
            destroy_rate=args.destroy_rate,
            time_limit_per_iter=max(5.0, args.time_limit / 4),
            max_iter=args.lns_iters,
            seed=args.seed,
        )
        lns_sol = lns.solve(instance, cpsat_sol)
        lns_time = time.perf_counter() - t0
        print(f"lns:     obj={lns_sol.objective_value:.1f}  "
              f"placed={len(lns_sol.placements)}/{len(instance.blocks)}  "
              f"time={lns_time:.3f}s")
        final_sol = lns_sol

    if args.vis:
        save_solution(final_sol, instance, "solution.png")


if __name__ == "__main__":
    main()
