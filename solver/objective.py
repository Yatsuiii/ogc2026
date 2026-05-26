from __future__ import annotations
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .instance import Instance, Solution


class ObjectiveFunction(ABC):
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def evaluate(self, sol: "Solution", inst: "Instance") -> float: ...

    @abstractmethod
    def add_to_cpsat(self, model, cp_vars: dict, inst: "Instance") -> None:
        """Attach minimize/maximize directive to a live CpModel."""


class MinMakespan(ObjectiveFunction):
    """Minimize the completion time of the last block (max end time)."""

    def name(self) -> str:
        return "min_makespan"

    def evaluate(self, sol: "Solution", inst: "Instance") -> float:
        if not sol.placements:
            return float("inf")
        return max(p.end for p in sol.placements)

    def add_to_cpsat(self, model, cp_vars: dict, inst: "Instance") -> None:
        makespan = model.NewIntVar(0, inst.container.time_horizon or 10**6, "makespan")
        model.AddMaxEquality(makespan, [cp_vars[b.id]["end"] for b in inst.blocks])
        model.Minimize(makespan)


class MinBoundingArea(ObjectiveFunction):
    """Minimize the bounding box area (used width * used height) in 2D."""

    def name(self) -> str:
        return "min_bounding_area"

    def evaluate(self, sol: "Solution", inst: "Instance") -> float:
        if not sol.placements:
            return float("inf")
        max_x = max(
            p.x + inst.block_by_id(p.block_id).width for p in sol.placements
        )
        max_y = max(
            p.y + inst.block_by_id(p.block_id).height for p in sol.placements
        )
        return float(max_x * max_y)

    def add_to_cpsat(self, model, cp_vars: dict, inst: "Instance") -> None:
        W = inst.container.width
        H = inst.container.height
        max_x = model.NewIntVar(0, W, "max_x")
        max_y = model.NewIntVar(0, H, "max_y")
        model.AddMaxEquality(max_x, [cp_vars[b.id]["x_end"] for b in inst.blocks])
        model.AddMaxEquality(max_y, [cp_vars[b.id]["y_end"] for b in inst.blocks])
        area = model.NewIntVar(0, W * H, "area")
        model.AddMultiplicationEquality(area, [max_x, max_y])
        model.Minimize(area)
