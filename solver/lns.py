from __future__ import annotations
import random
from .instance import Instance, Solution
from .cpsat_model import CPSATModel
from .objective import ObjectiveFunction


class LNSSolver:
    def __init__(
        self,
        objective: ObjectiveFunction,
        destroy_rate: float = 0.3,
        time_limit_per_iter: float = 10.0,
        max_iter: int = 100,
        seed: int = 0,
    ):
        self.objective = objective
        self.destroy_rate = destroy_rate
        self.time_limit_per_iter = time_limit_per_iter
        self.max_iter = max_iter
        self.rng = random.Random(seed)

    def solve(self, instance: Instance, initial: Solution) -> Solution:
        incumbent = initial
        best_val = self.objective.evaluate(incumbent, instance)

        for iteration in range(self.max_iter):
            free_ids = self._destroy(incumbent, instance)
            candidate = self._repair(incumbent, free_ids, instance)

            if not candidate.placements:
                continue

            val = self.objective.evaluate(candidate, instance)
            if val < best_val:
                incumbent = candidate
                best_val = val
                print(f"  [LNS iter {iteration}] improved: {val:.2f}")

        incumbent.objective_value = best_val
        return incumbent

    def _destroy(self, sol: Solution, instance: Instance) -> set[int]:
        n_free = max(1, int(self.destroy_rate * len(instance.blocks)))
        block_ids = [b.id for b in instance.blocks]
        return set(self.rng.sample(block_ids, n_free))

    def _repair(self, sol: Solution, free_ids: set[int], instance: Instance) -> Solution:
        # Build a partial solution with only fixed placements as hints
        hint = Solution(
            placements=[p for p in sol.placements if p.block_id not in free_ids],
            objective_value=sol.objective_value,
        )
        cpsat = CPSATModel(instance, self.objective)
        return cpsat.solve(time_limit_s=self.time_limit_per_iter, hint=hint)
