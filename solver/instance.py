from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Block:
    id: int
    width: int
    height: int
    depth: int = 1
    duration: int = 0
    predecessors: list[int] = field(default_factory=list)

    @property
    def footprint(self) -> int:
        return self.width * self.height * self.depth


@dataclass
class Container:
    width: int
    height: int
    depth: int = 1
    time_horizon: int = 0


@dataclass
class Instance:
    container: Container
    blocks: list[Block]

    def block_by_id(self, block_id: int) -> Block:
        for b in self.blocks:
            if b.id == block_id:
                return b
        raise KeyError(block_id)

    @property
    def is_3d(self) -> bool:
        return self.container.depth > 1

    @property
    def has_scheduling(self) -> bool:
        return self.container.time_horizon > 0


@dataclass
class Placement:
    block_id: int
    x: int
    y: int
    z: int = 0
    start: int = 0
    end: int = 0


@dataclass
class Solution:
    placements: list[Placement]
    objective_value: float = 0.0

    def get(self, block_id: int) -> Placement | None:
        for p in self.placements:
            if p.block_id == block_id:
                return p
        return None

    def placed_ids(self) -> set[int]:
        return {p.block_id for p in self.placements}
