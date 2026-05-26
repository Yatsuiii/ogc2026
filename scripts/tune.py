#!/usr/bin/env python3
"""tune.py — Optuna sweep over LNS hyperparameters.

Run after June 15 when you have real instances to tune against.
For now works on synthetic instances.

Usage:
  python scripts/tune.py --n-blocks 50 --n-trials 50
"""
import argparse
import optuna
from solver.generator import generate_instance
from solver.cpsat_model import CPSATModel
from solver.lns import LNSSolver
from solver.objective import MinBoundingArea


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n-blocks", type=int, default=50)
    parser.add_argument("--n-trials", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    instance = generate_instance(n_blocks=args.n_blocks, seed=args.seed)
    obj = MinBoundingArea()

    # Get a CP-SAT baseline to start LNS from
    baseline = CPSATModel(instance, obj).solve(time_limit_s=30.0)
    if not baseline.placements:
        print("CP-SAT failed to find a baseline — increase time limit")
        return

    def optuna_objective(trial: optuna.Trial) -> float:
        destroy_rate = trial.suggest_float("destroy_rate", 0.1, 0.5)
        time_limit = trial.suggest_float("time_limit_per_iter", 5.0, 30.0)
        max_iter = trial.suggest_int("max_iter", 10, 100)

        lns = LNSSolver(
            objective=obj,
            destroy_rate=destroy_rate,
            time_limit_per_iter=time_limit,
            max_iter=max_iter,
            seed=trial.number,
        )
        sol = lns.solve(instance, baseline)
        return obj.evaluate(sol, instance)

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="minimize")
    study.optimize(optuna_objective, n_trials=args.n_trials, show_progress_bar=True)

    print("\nBest params:")
    for k, v in study.best_params.items():
        print(f"  {k}: {v}")
    print(f"Best value: {study.best_value:.2f}")
    print(f"Baseline:   {obj.evaluate(baseline, instance):.2f}")


if __name__ == "__main__":
    main()
