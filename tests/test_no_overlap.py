"""Verify that no two placed blocks overlap in any solved solution."""
import pytest
from solver.generator import generate_instance
from solver.cpsat_model import CPSATModel
from solver.objective import MinBoundingArea


def blocks_overlap_2d(p1, b1, p2, b2) -> bool:
    x_overlap = p1.x < p2.x + b2.width and p2.x < p1.x + b1.width
    y_overlap = p1.y < p2.y + b2.height and p2.y < p1.y + b1.height
    return x_overlap and y_overlap


@pytest.mark.parametrize("n_blocks,seed", [
    (10, 0), (10, 1), (20, 2), (30, 3), (50, 4),
])
def test_no_overlap(n_blocks, seed):
    instance = generate_instance(n_blocks=n_blocks, seed=seed)
    sol = CPSATModel(instance, MinBoundingArea()).solve(time_limit_s=15.0)

    assert sol.placements, "CP-SAT found no solution"
    assert len(sol.placements) == len(instance.blocks), "not all blocks placed"

    placements = {p.block_id: p for p in sol.placements}
    blocks = {b.id: b for b in instance.blocks}

    ids = list(placements.keys())
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            pi, pj = placements[ids[i]], placements[ids[j]]
            bi, bj = blocks[ids[i]], blocks[ids[j]]
            assert not blocks_overlap_2d(pi, bi, pj, bj), (
                f"blocks {ids[i]} and {ids[j]} overlap: "
                f"({pi.x},{pi.y},{bi.width}x{bi.height}) vs "
                f"({pj.x},{pj.y},{bj.width}x{bj.height})"
            )
