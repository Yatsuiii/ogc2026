from __future__ import annotations
import numpy as np
from .instance import Instance, Placement, Solution
from .objective import ObjectiveFunction, MinBoundingArea


class GreedyBL:
    """Bottom-Left heuristic. Sorts blocks by footprint descending, places
    each at the first free bottom-left cell. O(n * W * H) per block.

    Precedences are NOT enforced — this is a warm-start hint for CP-SAT only.
    """

    def solve(self, instance: Instance, objective: ObjectiveFunction | None = None) -> Solution:
        if objective is None:
            objective = MinBoundingArea()

        W = instance.container.width
        H = instance.container.height
        D = instance.container.depth

        grid = np.zeros((W, H, D), dtype=np.int8)

        blocks = sorted(instance.blocks, key=lambda b: b.footprint, reverse=True)
        placements: list[Placement] = []

        for block in blocks:
            placed = False
            for z in range(D - block.depth + 1):
                for y in range(H - block.height + 1):
                    for x in range(W - block.width + 1):
                        region = grid[x:x + block.width, y:y + block.height, z:z + block.depth]
                        if region.sum() == 0:
                            grid[x:x + block.width, y:y + block.height, z:z + block.depth] = 1
                            placements.append(Placement(
                                block_id=block.id,
                                x=x, y=y, z=z,
                                start=0,
                                end=block.duration,
                            ))
                            placed = True
                            break
                    if placed:
                        break
                if placed:
                    break

            if not placed:
                # Instance too dense for greedy — leave block unplaced
                # (CP-SAT will handle it properly)
                pass

        sol = Solution(placements=placements)
        sol.objective_value = objective.evaluate(sol, instance)
        return sol
