"""Smoke tests for the instance generator."""
from solver.generator import generate_instance


def test_block_dims_fit_container():
    inst = generate_instance(n_blocks=50, seed=99)
    W, H = inst.container.width, inst.container.height
    for block in inst.blocks:
        assert block.width <= W, f"block {block.id} width {block.width} > container {W}"
        assert block.height <= H, f"block {block.id} height {block.height} > container {H}"


def test_3d_block_dims_fit():
    inst = generate_instance(n_blocks=20, seed=7, mode="3d")
    D = inst.container.depth
    for block in inst.blocks:
        assert block.depth <= D


def test_precedence_dag_acyclic():
    inst = generate_instance(n_blocks=30, seed=5)
    # Edges only go from lower to higher id — guaranteed acyclic by generator
    for block in inst.blocks:
        for pred_id in block.predecessors:
            assert pred_id < block.id, "generator produced backward edge"


def test_instance_count():
    inst = generate_instance(n_blocks=15, seed=1)
    assert len(inst.blocks) == 15
