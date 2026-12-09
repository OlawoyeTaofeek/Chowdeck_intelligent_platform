"""WHAT to ingest: the source tables, their primary keys, cursor and per-table settings.

This is the single place that lists the tables. The dlt extract (pipeline.py) reads it, and
the Spark bronze job will import it too, so both always agree on the primary keys.

Facts about the source (checked 2026-12-08, schema `app` in Postgres):
- 19 tables. Each has a single-column primary key and an `updated_at` column.
- Every table has a trigger that sets `updated_at` on each UPDATE, so `updated_at` is a safe
  cursor for incremental loads.
- Fact tables (big, growing): orders, order_items, payments, deliveries, reviews.
  The rest are dimensions and config tables (small).

Look up a primary key yourself:  \\d app.<table>  in psql, or in Trino:
    SHOW CREATE TABLE postgres.app.<table>
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SOURCE_SCHEMA = "app"


def pii(*columns: str) -> dict[str, dict[str, Any]]:
    """Label columns as personal data. Masking happens downstream (silver, Snowflake, AI agent).

    A NEW dict per column: dlt writes into hint dicts, so one shared dict would get mixed up.
    """
    return {column: {"x-pii": True} for column in columns}


@dataclass(frozen=True)
class SourceTable:
    """One source table and everything the pipelines need to know about it.

    name             the table name in Postgres (and the folder name in landing)
    primary_key      the column bronze MERGEs on
    cursor           the column for incremental loading
    schema_contract  None = use the source's contract. A table's own contract REPLACES the
                     source's, so give all three keys (tables, columns, data_type).
    column_hints     extra dlt column hints for this table, e.g. PII labels
    """

    name: str
    primary_key: str
    cursor: str = "updated_at"
    schema_contract: dict[str, str] | None = None
    column_hints: dict[str, dict[str, Any]] = field(default_factory=dict)


TABLES: tuple[SourceTable, ...] = (
    # Facts: big and growing
    SourceTable(
        name="orders",
        primary_key="order_id",
        column_hints=pii("delivery_address", "delivery_latitude", "delivery_longitude"),
    ),
    SourceTable(name="order_items", primary_key="order_item_id"),
    SourceTable(
        name="payments",
        primary_key="payment_id",
        # money table: a new column must be reviewed, not silently accepted
        schema_contract={"tables": "evolve", "columns": "freeze", "data_type": "freeze"},
    ),
    SourceTable(name="deliveries", primary_key="delivery_id"),
    SourceTable(name="reviews", primary_key="review_id"),
    # Entities
    SourceTable(
        name="customers",
        primary_key="customer_id",
        column_hints=pii("first_name", "last_name", "email", "phone_number", "date_of_birth"),
    ),
    SourceTable(
        name="customer_addresses",
        primary_key="customer_address_id",
        column_hints=pii("address_line", "latitude", "longitude"),
    ),
    SourceTable(name="restaurants", primary_key="restaurant_id"),
    SourceTable(name="menu_items", primary_key="menu_item_id"),
    SourceTable(
        name="riders",
        primary_key="rider_id",
        column_hints=pii("first_name", "last_name", "email", "phone_number", "date_of_birth"),
    ),
    # Geography
    SourceTable(name="countries", primary_key="country_code"),
    SourceTable(name="cities", primary_key="city_id"),
    SourceTable(name="neighborhoods", primary_key="neighborhood_id"),
    SourceTable(name="delivery_zones", primary_key="delivery_zone_id"),
    SourceTable(name="market_launches", primary_key="market_launch_id"),
    # Pricing and config
    SourceTable(name="tax_configs", primary_key="tax_config_id"),
    SourceTable(name="delivery_fee_configs", primary_key="delivery_fee_config_id"),
    SourceTable(name="service_charge_configs", primary_key="service_charge_config_id"),
    SourceTable(name="restaurant_commission_configs", primary_key="restaurant_commission_config_id"),
)


def get_tables(names: list[str] | None = None) -> tuple[SourceTable, ...]:
    """Return all tables, or only the named ones in the order given.

    Names are matched case-insensitively and duplicates are dropped.
    Raises ValueError for unknown names, so a typo fails before anything runs.
    """
    if not names:
        return TABLES

    by_name = {table.name: table for table in TABLES}
    wanted = list(dict.fromkeys(name.strip().lower() for name in names))  # dedupe, keep order

    unknown = [name for name in wanted if name not in by_name]
    if unknown:
        raise ValueError(
            f"Unknown table(s): {', '.join(unknown)}. "
            f"Valid tables: {', '.join(sorted(by_name))}"
        )

    return tuple(by_name[name] for name in wanted)
