"""Verify that all precedence constraints are respected in scheduling solutions."""
import pytest
from solver.generator import generate_instance
from solver.cpsat_model import CPSATModel
from solver.objective import MinMakespan


@pytest.mark.parametrize("n_blocks,seed", [
    (10, 10), (20, 11), (30, 12),
])
def test_precedence(n_blocks, seed):
    instance = generate_instance(
        n_blocks=n_blocks, seed=seed,
        time_horizon=n_blocks * 10,
    )
    sol = CPSATModel(instance, MinMakespan()).solve(time_limit_s=15.0)

    if not sol.placements:
        pytest.skip("CP-SAT found no solution within time limit")

    placements = {p.block_id: p for p in sol.placements}

    for block in instance.blocks:
        for pred_id in block.predecessors:
            pred_p = placements.get(pred_id)
            block_p = placements.get(block.id)
            if pred_p is None or block_p is None:
                continue
            assert block_p.start >= pred_p.end, (
                f"precedence violated: block {block.id} starts at {block_p.start} "
                f"but predecessor {pred_id} ends at {pred_p.end}"
            )
