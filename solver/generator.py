from __future__ import annotations
import random
from .instance import Block, Container, Instance


def generate_instance(
    n_blocks: int,
    seed: int = 42,
    mode: str = "2d",
    container_width: int = 100,
    container_height: int = 100,
    container_depth: int = 1,
    time_horizon: int = 0,
    precedence_prob: float = 0.2,
) -> Instance:
    """Generate a random feasible instance.

    Block dims are drawn from [1, container_dim // 4] so all blocks fit.
    Precedences form a DAG (edges only go forward in topological order).
    """
    rng = random.Random(seed)

    if mode == "3d":
        container_depth = max(container_depth, 10)

    container = Container(
        width=container_width,
        height=container_height,
        depth=container_depth if mode == "3d" else 1,
        time_horizon=time_horizon,
    )

    max_w = max(1, container_width // 4)
    max_h = max(1, container_height // 4)
    max_d = max(1, container_depth // 4) if mode == "3d" else 1
    max_dur = max(1, time_horizon // (n_blocks + 1)) if time_horizon > 0 else 0

    blocks: list[Block] = []
    for i in range(n_blocks):
        predecessors: list[int] = []
        if i > 0:
            for j in range(i):
                if rng.random() < precedence_prob:
                    predecessors.append(j)
        blocks.append(Block(
            id=i,
            width=rng.randint(1, max_w),
            height=rng.randint(1, max_h),
            depth=rng.randint(1, max_d) if mode == "3d" else 1,
            duration=rng.randint(1, max_dur) if max_dur > 0 else 0,
            predecessors=predecessors,
        ))

    return Instance(container=container, blocks=blocks)
