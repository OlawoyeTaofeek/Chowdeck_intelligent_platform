"""Run a generation: reference data, then one time batch after another.

    reference data          countries, cities, zones, neighborhoods, launches,
                            tax / fee / commission / service-charge configs
    population (in memory)  customers, addresses, restaurants, menus, riders,
                            each with its real creation time
    for each time batch b   the population rows created during b
                            + the orders of b (items, payments, deliveries, reviews)
                            -> validated -> loaded in ONE transaction
                            -> recorded in the state file

Everything is derived from the seed, and IDs come from GenerationState under
stable batch ids. So a run interrupted at any point resumes with exactly the
data an uninterrupted run would have produced, and ``--until-batch`` lets you
load the source incrementally, one simulated week at a time, the way a real
OLTP database fills up, which is what the downstream incremental pipelines
need to be tested against.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import GenerationConfig
from .customer_addresses import generate_customer_addresses
from .customers import generate_customers
from .geography import World
from .menu import generate_menu_items
from .orders import Marketplace, batch_id, generate_order_batch, orders_per_batch
from .reference_data import (
    REFERENCE_BATCH_ID,
    REFERENCE_DATA_STEP,
    generate_reference_data,
    mark_reference_data_complete,
)
from .restaurants import generate_restaurants
from .reviews import QualityBook
from .riders import generate_riders
from .state import GenerationState, StateError
from .validation import DataValidator, ValidationContext
from .writers.postgres import PostgresWriter

Log = Callable[[str], None]

REFERENCE_ENTITIES = (
    ("countries", "countries"),
    ("cities", "cities"),
    ("delivery_zones", "delivery_zones"),
    ("neighborhoods", "neighborhoods"),
    ("market_launches", "market_launches"),
    ("tax_configs", "tax_configs"),
    ("delivery_fee_configs", "delivery_fee_configs"),
    ("restaurant_commission_configs", "restaurant_commission_configs"),
    ("service_charge_configs", "service_charge_configs"),
)
BATCH_ENTITIES = (
    "customers",
    "customer_addresses",
    "restaurants",
    "menu_items",
    "riders",
    "orders",
    "order_items",
    "payments",
    "deliveries",
    "reviews",
)


class GenerationError(RuntimeError):
    pass


@dataclass(slots=True)
class Population:
    customers: list
    customer_addresses: list
    restaurants: list
    menu_items: list
    riders: list

    def by_batch(self, config: GenerationConfig) -> dict[int, dict[str, list]]:
        """batch_no -> entity -> rows created during that batch."""
        grouped: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        for entity in ("customers", "customer_addresses", "restaurants", "menu_items", "riders"):
            for row in getattr(self, entity):
                grouped[batch_of(config, row.created_at)][entity].append(row)
        return grouped


def batch_of(config: GenerationConfig, at: datetime) -> int:
    index = int((at - config.simulation_start) / config.batch_window) + 1
    return min(max(index, 1), config.batch_count)


def state_path(config: GenerationConfig, dry_run: bool) -> Path:
    name = "dry_run_state.json" if dry_run else "generation_state.json"
    return config.output_dir / name


def _open_state(
    config: GenerationConfig, writer: PostgresWriter | None, path: Path, fresh: bool, log: Log
) -> GenerationState:
    if fresh:
        if writer is not None:
            log("--fresh: emptying all 19 app tables")
            writer.truncate_all()
        path.unlink(missing_ok=True)

    if path.exists():
        state = GenerationState.load(config, path)
        log(f"Resuming run {state.run_id[:8]} from {path}")
        return state

    if writer is not None and writer.has_data():
        raise GenerationError(
            "The database already contains data, but there is no state file at "
            f"{path}. Run again with --fresh to empty the tables and start over "
            "(or restore the state file to resume)."
        )
    state = GenerationState.create(config, path)
    log(f"New run {state.run_id[:8]} (state: {path})")
    return state


def run(
    config: GenerationConfig,
    *,
    dsn: str | None,
    fresh: bool = False,
    until_batch: int | None = None,
    next_batches: int | None = None,
    dry_run: bool = False,
    log: Log = print,
) -> dict[str, int]:
    """Generate (and unless dry_run, load) data. Returns rows per table.

    ``until_batch``: stop after that batch number. ``next_batches``: load that
    many batches beyond what is already loaded (what a scheduler calls).
    """
    if until_batch is not None and next_batches is not None:
        raise GenerationError("Use either --until-batch or --next, not both")
    if until_batch is not None and not 1 <= until_batch <= config.batch_count:
        raise GenerationError(f"--until-batch must be between 1 and {config.batch_count}")
    if next_batches is not None and next_batches < 1:
        raise GenerationError("--next must be at least 1")

    writer = None if dry_run else PostgresWriter(dsn or "")
    try:
        path = state_path(config, dry_run)
        state = _open_state(config, writer, path, fresh or dry_run, log)
        if next_batches is not None:
            done = state.get_completed_batches("orders")
            if done >= config.batch_count:
                log(
                    f"All {config.batch_count} batches are already loaded: the simulation "
                    "has reached its end date. Use a bigger profile or --fresh to start over."
                )
            last_batch = min(done + next_batches, config.batch_count)
        else:
            last_batch = config.batch_count if until_batch is None else until_batch
        return _run(config, state, writer, last_batch, log)
    except StateError as exc:
        raise GenerationError(str(exc)) from exc
    finally:
        if writer is not None:
            writer.close()


def _run(
    config: GenerationConfig,
    state: GenerationState,
    writer: PostgresWriter | None,
    last_batch: int,
    log: Log,
) -> dict[str, int]:
    started = time.perf_counter()
    context = ValidationContext()
    totals: dict[str, int] = defaultdict(int)

    # ---- reference data ------------------------------------------------------
    reference = generate_reference_data(config, state)
    if state.is_step_completed(REFERENCE_DATA_STEP):
        context.add_records(reference.all_records)
    else:
        _validate(config, context, reference.all_records)
        if writer is not None:
            writer.write(reference.all_records)
        context.add_records(reference.all_records)
        for entity, attr in REFERENCE_ENTITIES:
            state.record_batch(entity, len(getattr(reference, attr)), REFERENCE_BATCH_ID)
        mark_reference_data_complete(state)
        log(f"Reference data: {_fmt(reference.summary())}")
    for entity, attr in REFERENCE_ENTITIES:
        totals[entity] = len(getattr(reference, attr))

    # ---- population (deterministic, held in memory) -----------------------------
    world = World(reference)
    customers = generate_customers(config, world, state)
    restaurants = generate_restaurants(config, world, state)
    population = Population(
        customers=customers,
        customer_addresses=generate_customer_addresses(config, world, state, customers),
        restaurants=restaurants,
        menu_items=generate_menu_items(config, state, restaurants),
        riders=generate_riders(config, world, state),
    )
    by_batch = population.by_batch(config)
    market = Marketplace(
        config,
        customers,
        population.customer_addresses,
        restaurants,
        population.menu_items,
        population.riders,
    )
    quality = QualityBook(config.seed)
    order_counts = orders_per_batch(config)
    log(
        f"Population: {len(customers):,} customers, {len(population.customer_addresses):,} "
        f"addresses, {len(restaurants):,} restaurants, {len(population.menu_items):,} menu "
        f"items, {len(population.riders):,} riders"
    )

    # ---- time batches ---------------------------------------------------------------
    for batch_no in range(1, last_batch + 1):
        bid = batch_id(batch_no)
        new_rows = by_batch.get(batch_no, {})
        population_rows = [row for entity in BATCH_ENTITIES[:5] for row in new_rows.get(entity, [])]

        if state.is_batch_recorded("orders", bid):
            context.add_records(population_rows)
            for entity in BATCH_ENTITIES:
                totals[entity] += int(state.last_batch_ids.get(f"{entity}:{bid}", 0))
            continue

        t0 = time.perf_counter()
        start, end = config.batch_bounds(batch_no)
        orders = generate_order_batch(
            config, world, market, state, quality, batch_no, order_counts[batch_no - 1]
        )
        records = population_rows + orders.records()
        _validate(config, context, records, finalize=[o.order_id for o in orders.orders])
        if writer is not None:
            written = writer.write(
                records,
                refresh_as_of=config.cutoff(batch_no),
                batch_no=batch_no,
                window=(start, config.cutoff(batch_no)),
                changes=orders.changes,
                release_schema=batch_no >= (config.problems.schema_release_batch or batch_no + 1),
            )
            applied = written.get("changes_applied", 0)
        else:
            applied = 0
        context.add_records(population_rows)

        counts = {entity: len(new_rows.get(entity, [])) for entity in BATCH_ENTITIES[:5]}
        counts.update(
            orders=len(orders.orders),
            order_items=len(orders.order_items),
            payments=len(orders.payments),
            deliveries=len(orders.deliveries),
            reviews=len(orders.reviews),
        )
        for entity, count in counts.items():
            state.record_batch(entity, count, bid)
            totals[entity] += count
        state.set_simulation_time(config.cutoff(batch_no))
        state.add_checkpoint("last_completed_batch", bid)
        log(
            f"Batch {batch_no:>3}/{config.batch_count} {start:%Y-%m-%d}..{end:%Y-%m-%d}  "
            f"orders {counts['orders']:>7,}  customers +{counts['customers']:,}  "
            f"restaurants +{counts['restaurants']:,}  riders +{counts['riders']:,}  "
            f"reviews {counts['reviews']:,}  changes +{len(orders.changes):,} planned, "
            f"{applied:,} applied  ({time.perf_counter() - t0:.1f}s)"
        )

    if writer is not None:
        writer.sync_identity_sequences()
    if last_batch == config.batch_count:
        state.mark_step_completed("all_batches")
    log(f"Done in {time.perf_counter() - started:.1f}s")
    return dict(totals)


def _validate(
    config: GenerationConfig,
    context: ValidationContext,
    records: Sequence[object],
    finalize: Sequence[int] = (),
) -> None:
    if config.validate_records:
        DataValidator(context).validate(records, register=False, finalize_order_ids=finalize)


def _fmt(summary: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in summary.items() if k != "total")
