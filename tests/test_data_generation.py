"""Unit tests for the synthetic data generator (no database needed).

A tiny configuration is generated fully in memory, with validation.py on, so
every batch is checked against the same rules the database enforces.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pytest

from chowdeck_intelligent_platform.data_generation import generator
from chowdeck_intelligent_platform.data_generation.config import (
    PipelineProblems,
    VolumeTargets,
    get_config,
)
from chowdeck_intelligent_platform.data_generation.distributions import split_total
from chowdeck_intelligent_platform.data_generation.orders import (
    Marketplace,
    generate_order_batch,
    orders_per_batch,
)
from chowdeck_intelligent_platform.data_generation.state import GenerationState


def tiny_config(tmp_path: Path, seed: int = 7):
    return get_config(
        "small",
        seed=seed,
        volumes=VolumeTargets(customers=120, restaurants=12, menu_items=240, orders=900),
        batch_count=3,
        problems=PipelineProblems.none(),
        output_dir=tmp_path,
    )


def test_tiny_run_is_valid_and_hits_volume_targets(tmp_path: Path) -> None:
    config = tiny_config(tmp_path)
    state = GenerationState.create(config, tmp_path / "state.json")

    totals = generator._run(config, state, writer=None, last_batch=3, log=lambda _: None)

    assert totals["customers"] == 120
    assert totals["restaurants"] == 12
    assert totals["menu_items"] == 240
    assert totals["orders"] == 900
    assert totals["order_items"] >= totals["orders"]
    assert totals["payments"] >= totals["orders"]
    for step in ("reference_data", "all_batches"):
        assert state.is_step_completed(step)


def test_same_seed_same_data_different_seed_different_data(tmp_path: Path) -> None:
    def first_batch(seed: int, folder: str):
        config = tiny_config(tmp_path / folder, seed)
        state = GenerationState.create(config, tmp_path / folder / "state.json")
        totals = generator._run(config, state, writer=None, last_batch=1, log=lambda _: None)
        return totals, state.id_reservations

    assert first_batch(7, "a") == first_batch(7, "b")
    assert first_batch(7, "a2")[0] != first_batch(8, "c")[0]


def test_retried_batch_gets_identical_rows(tmp_path: Path) -> None:
    """A batch regenerated after a crash must reuse the same IDs and values."""
    from chowdeck_intelligent_platform.data_generation.customer_addresses import (
        generate_customer_addresses,
    )
    from chowdeck_intelligent_platform.data_generation.customers import generate_customers
    from chowdeck_intelligent_platform.data_generation.geography import World
    from chowdeck_intelligent_platform.data_generation.menu import generate_menu_items
    from chowdeck_intelligent_platform.data_generation.reference_data import (
        generate_reference_data,
    )
    from chowdeck_intelligent_platform.data_generation.restaurants import generate_restaurants
    from chowdeck_intelligent_platform.data_generation.reviews import QualityBook
    from chowdeck_intelligent_platform.data_generation.riders import generate_riders

    config = tiny_config(tmp_path)
    state = GenerationState.create(config, tmp_path / "state.json")

    def build():
        world = World(generate_reference_data(config, state))
        customers = generate_customers(config, world, state)
        restaurants = generate_restaurants(config, world, state)
        market = Marketplace(
            config,
            customers,
            generate_customer_addresses(config, world, state, customers),
            restaurants,
            generate_menu_items(config, state, restaurants),
            generate_riders(config, world, state),
        )
        batch = generate_order_batch(
            config, world, market, state, QualityBook(config.seed), 2, orders_per_batch(config)[1]
        )
        return [asdict(record) for record in batch.records()]

    assert build() == build()


def test_order_volume_grows_and_sums_exactly(tmp_path: Path) -> None:
    config = get_config("small", output_dir=tmp_path)
    counts = orders_per_batch(config)
    assert sum(counts) == config.volumes.orders
    assert counts == sorted(counts)
    assert counts[-1] > counts[0] * 2


@pytest.mark.parametrize("total", [0, 1, 7, 1_000])
def test_split_total_is_exact(total: int) -> None:
    assert sum(split_total(total, [0.2, 1.0, 3.3])) == total
