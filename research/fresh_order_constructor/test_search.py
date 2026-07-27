from __future__ import annotations

import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import search  # noqa: E402


def test_seed_orders_are_deterministic_permutations() -> None:
    problem = search.load_instance("prob_1")
    first = search.seed_orders(problem)
    second = search.seed_orders(problem)
    expected = list(range(len(problem["blocks"])))
    assert first == second
    assert set(first) == {"edd", "release", "schedule_first"}
    for order in first.values():
        assert sorted(order) == expected


def test_prob26_is_protected(monkeypatch) -> None:
    monkeypatch.delenv("FRESH_ALLOW_P26", raising=False)
    try:
        search._guard("prob_26")
    except SystemExit as exc:
        assert "PROTECTED prob_26" in str(exc)
    else:
        raise AssertionError("prob_26 guard did not fire")


def test_guard_allows_other_instances() -> None:
    search._guard("prob_31")


def test_guided_mutation_preserves_permutation() -> None:
    order = list(range(12))
    parent = search.Individual(order, 0.0, [], None, [])
    reverse_rank = {bid: 11 - bid for bid in order}
    child, first_change = search._mutate_guided(
        parent, random.Random(7), [reverse_rank])
    assert sorted(child) == order
    assert child != order
    assert 0 <= first_change < len(order)
