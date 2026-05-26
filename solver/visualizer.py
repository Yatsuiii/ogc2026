from __future__ import annotations
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from .instance import Instance, Solution


def plot_solution(solution: Solution, instance: Instance, ax=None) -> plt.Figure:
    fig = None
    if ax is None:
        fig, ax = plt.subplots(figsize=(8, 8))

    W = instance.container.width
    H = instance.container.height

    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.set_aspect("equal")
    ax.set_title(f"Solution — {len(solution.placements)} blocks placed")
    ax.set_xlabel("x")
    ax.set_ylabel("y")

    # Container boundary
    container_rect = mpatches.Rectangle(
        (0, 0), W, H,
        linewidth=2, edgecolor="black", facecolor="none"
    )
    ax.add_patch(container_rect)

    cmap = plt.cm.get_cmap("tab20", max(len(instance.blocks), 1))

    for p in solution.placements:
        block = instance.block_by_id(p.block_id)
        color = cmap(p.block_id % 20)
        rect = mpatches.Rectangle(
            (p.x, p.y), block.width, block.height,
            linewidth=1, edgecolor="black", facecolor=color, alpha=0.7
        )
        ax.add_patch(rect)
        cx = p.x + block.width / 2
        cy = p.y + block.height / 2
        ax.text(cx, cy, str(p.block_id), ha="center", va="center", fontsize=7)

    if fig is not None:
        fig.tight_layout()
    return fig or ax.get_figure()


def save_solution(solution: Solution, instance: Instance, path: str) -> None:
    fig = plot_solution(solution, instance)
    fig.savefig(path, dpi=150)
    plt.close(fig)
    print(f"saved {path}")
