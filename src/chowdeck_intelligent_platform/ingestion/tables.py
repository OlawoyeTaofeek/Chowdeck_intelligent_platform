"""WHAT to ingest: the source tables, their primary keys and cursor columns.

This is the single place that lists the tables. The dlt extract (pipeline.py) reads it, and
the Spark bronze job will import it too, so both always agree on the primary keys.

Facts about the source (checked 2026-12-08, schema `app` in Postgres):
- 19 tables. Each has a single-column primary key and an `updated_at` column.
- Every table has a trigger that sets `updated_at` on each UPDATE, so `updated_at` is a safe
  cursor for incremental loads.
- Fact tables (big, growing): orders, order_items, payments, deliveries, reviews.
  The rest are dimensions and config tables (small).

Tables:
    cities, countries, customer_addresses, customers, deliveries, delivery_fee_configs,
    delivery_zones, market_launches, menu_items, neighborhoods, order_items, orders,
    payments, restaurant_commission_configs, restaurants, reviews, riders,
    service_charge_configs, tax_configs

Look up a primary key yourself:  \\d app.<table>  in psql, or in Trino:
    SHOW CREATE TABLE postgres.app.<table>
"""

from __future__ import annotations

from dataclasses import dataclass

SOURCE_SCHEMA = "app"


@dataclass(frozen=True)
class SourceTable:
    """One source table to ingest.

    TODO: decide which fields you need. At least:
      - name         the table name in Postgres
      - primary_key  the column bronze will MERGE on
      - cursor       the column for incremental loading (default "updated_at")
    Optional ideas: is_fact (bronze partitions only the fact tables), partition_column.
    """

    name: str
    # TODO: add the other fields
    primary_key: str
    cursor: str


# TODO: start with ONLY orders. Add the other 18 once the orders load works end to end.
TABLES: tuple[SourceTable, ...] = (
    # Facts: big and growing
    SourceTable(name="orders", primary_key="order_id", cursor="updated_at"),
    SourceTable(name="order_items", primary_key="order_item_id", cursor="updated_at"),
    SourceTable(name="payments", primary_key="payment_id", cursor="updated_at"),
    SourceTable(name="deliveries", primary_key="delivery_id", cursor="updated_at"),
    SourceTable(name="reviews", primary_key="review_id", cursor="updated_at"),
    # Entities
    SourceTable(name="customers", primary_key="customer_id", cursor="updated_at"),
    SourceTable(name="customer_addresses", primary_key="customer_address_id", cursor="updated_at"),
    SourceTable(name="restaurants", primary_key="restaurant_id", cursor="updated_at"),
    SourceTable(name="menu_items", primary_key="menu_item_id", cursor="updated_at"),
    SourceTable(name="riders", primary_key="rider_id", cursor="updated_at"),
    # Geography
    SourceTable(name="countries", primary_key="country_code", cursor="updated_at"),
    SourceTable(name="cities", primary_key="city_id", cursor="updated_at"),
    SourceTable(name="neighborhoods", primary_key="neighborhood_id", cursor="updated_at"),
    SourceTable(name="delivery_zones", primary_key="delivery_zone_id", cursor="updated_at"),
    SourceTable(name="market_launches", primary_key="market_launch_id", cursor="updated_at"),
    # Pricing and config
    SourceTable(name="tax_configs", primary_key="tax_config_id", cursor="updated_at"),
    SourceTable(name="delivery_fee_configs", primary_key="delivery_fee_config_id", cursor="updated_at"),
    SourceTable(name="service_charge_configs", primary_key="service_charge_config_id", cursor="updated_at"),
    SourceTable(
        name="restaurant_commission_configs",
        primary_key="restaurant_commission_config_id",
        cursor="updated_at",
    ),
)


def get_tables(names: list[str] | None = None) -> tuple[SourceTable, ...]:
    """Return all tables, or only the named ones.

    TODO:
      - names is None or empty -> return TABLES
      - otherwise return the matching tables, in the order given
      - an unknown name -> raise ValueError that lists the unknown names AND the valid ones
        (a typo on the command line should fail loudly, not silently load nothing)
    """
    by_name = {table.name: table for table in TABLES}
    wanted = list(dict.fromkeys(name.strip().lower() for name in names))

    unknown = [name for name in wanted if name not in by_name]
    if unknown:
        raise ValueError(
            f"Unknown table(s): {', '.join(unknown)}. "
            f"Valid tables: {', '.join(sorted(by_name))}"
        )

    return tuple(by_name[name] for name in wanted)