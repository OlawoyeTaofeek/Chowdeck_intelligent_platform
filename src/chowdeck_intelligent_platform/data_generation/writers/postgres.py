"""Load generated records into the PostgreSQL source schema (``app``).

* COPY, not INSERT: an order of magnitude faster for bulk loads.
* One transaction per write: a batch is either fully loaded or not at all.
* Idempotent: rows with the batch's IDs are deleted first (children before
  parents), then copied in (parents before children). A batch that was loaded
  but not yet recorded in the state file (crash in between) can simply be
  written again.
* Later changes to earlier rows (sim.changes, see changes.py): a batch stores
  the changes it plans (replacing any from a previous attempt), then applies
  the ones due in it as upserts that keep the planned updated_at
  (app.preserve_updated_at, migrations 013/014).
* Schema evolution: an "app release" (``release_schema=True``) runs SCHEMA_RELEASE in the
  week's transaction. Until then the new columns do not exist, so COPY and upserts only
  use the columns the table has right now. A fresh run drops them again.
* After each time batch the restaurant / rider rating snapshots are refreshed
  from reviews and deliveries, stamped with *simulation* time rather than the
  wall clock (see sql/postgres/013_loader_updated_at.sql).
"""

from __future__ import annotations

import operator
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import fields
from datetime import datetime
from typing import Self

import psycopg

from ..changes import SourceChange, payload
from ..models import (
    City,
    Country,
    Customer,
    CustomerAddress,
    Delivery,
    DeliveryFeeConfig,
    DeliveryZone,
    MarketLaunch,
    MenuItem,
    Neighborhood,
    Order,
    OrderItem,
    Payment,
    Restaurant,
    RestaurantCommissionConfig,
    Review,
    Rider,
    ServiceChargeConfig,
    TaxConfig,
)

SCHEMA = "app"

# (record type, table, primary key) in foreign-key order: parents first.
TABLES: tuple[tuple[type, str, str], ...] = (
    (Country, "countries", "country_code"),
    (City, "cities", "city_id"),
    (DeliveryZone, "delivery_zones", "delivery_zone_id"),
    (Neighborhood, "neighborhoods", "neighborhood_id"),
    (MarketLaunch, "market_launches", "market_launch_id"),
    (TaxConfig, "tax_configs", "tax_config_id"),
    (DeliveryFeeConfig, "delivery_fee_configs", "delivery_fee_config_id"),
    (
        RestaurantCommissionConfig,
        "restaurant_commission_configs",
        "restaurant_commission_config_id",
    ),
    (ServiceChargeConfig, "service_charge_configs", "service_charge_config_id"),
    (Customer, "customers", "customer_id"),
    (CustomerAddress, "customer_addresses", "customer_address_id"),
    (Restaurant, "restaurants", "restaurant_id"),
    (MenuItem, "menu_items", "menu_item_id"),
    (Rider, "riders", "rider_id"),
    (Order, "orders", "order_id"),
    (OrderItem, "order_items", "order_item_id"),
    (Payment, "payments", "payment_id"),
    (Delivery, "deliveries", "delivery_id"),
    (Review, "reviews", "review_id"),
)
TABLE_NAMES = tuple(table for _, table, _ in TABLES)
TABLE_OF = {cls: (table, pk) for cls, table, pk in TABLES}
SIM_TABLES = ("sim.changes", "sim.batches")

# The app release that adds tipping (PipelineProblems.schema_release_batch).
SCHEMA_RELEASE = ("ALTER TABLE app.orders ADD COLUMN IF NOT EXISTS rider_tip NUMERIC(12,2)",)
SCHEMA_RELEASE_UNDO = ("ALTER TABLE app.orders DROP COLUMN IF EXISTS rider_tip",)

_REFRESH_SQL = (
    "SELECT set_config('app.preserve_updated_at', 'on', true)",
    """
    UPDATE app.restaurants r
       SET rating = s.avg_rating, rating_count = s.n,
           updated_at = GREATEST(r.updated_at, %(as_of)s)
      FROM (SELECT restaurant_id, round(avg(rating), 2) AS avg_rating, count(*) AS n
              FROM app.reviews
             WHERE review_type = 'restaurant' AND restaurant_id = ANY(%(restaurant_ids)s)
             GROUP BY restaurant_id) s
     WHERE r.restaurant_id = s.restaurant_id
    """,
    """
    UPDATE app.riders r
       SET rating = COALESCE(s.avg_rating, r.rating),
           last_active_at = GREATEST(r.last_active_at, a.last_at),
           updated_at = GREATEST(r.updated_at, %(as_of)s, a.last_at)
      FROM (SELECT rider_id, max(COALESCE(delivered_at, pickup_at, assigned_at)) AS last_at
              FROM app.deliveries
             WHERE rider_id = ANY(%(rider_ids)s)
             GROUP BY rider_id) a
      LEFT JOIN (SELECT rider_id, round(avg(rating), 2) AS avg_rating
                   FROM app.reviews
                  WHERE review_type = 'rider' AND rider_id = ANY(%(rider_ids)s)
                  GROUP BY rider_id) s USING (rider_id)
     WHERE r.rider_id = a.rider_id
    """,
)


class PostgresWriter:
    def __init__(self, dsn: str) -> None:
        self._conn = psycopg.connect(dsn, autocommit=False)
        self._columns = {cls: tuple(f.name for f in fields(cls)) for cls, _, _ in TABLES}

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ writes

    def write(
        self,
        records: Iterable[object],
        *,
        refresh_as_of: datetime | None = None,
        batch_no: int | None = None,
        window: tuple[datetime, datetime] | None = None,
        changes: Sequence[SourceChange] = (),
        release_schema: bool = False,
    ) -> dict[str, int]:
        """Load ``records`` in one transaction. Returns rows written per table.

        With ``batch_no``: also store this batch's planned ``changes`` and apply
        the changes due in this batch (counted as ``changes_applied``).
        """
        grouped: dict[type, list] = defaultdict(list)
        for record in records:
            grouped[type(record)].append(record)
        unknown = set(grouped) - {cls for cls, _, _ in TABLES}
        if unknown:
            raise TypeError(f"No table for record types {sorted(c.__name__ for c in unknown)}")

        written: dict[str, int] = {}
        with self._conn.transaction(), self._conn.cursor() as cur:
            if release_schema:
                for statement in SCHEMA_RELEASE:
                    cur.execute(statement)
            existing = self._existing_columns(cur)
            for cls, table, pk in reversed(TABLES):  # children first
                rows = grouped.get(cls)
                if rows:
                    keys = [getattr(row, pk) for row in rows]
                    cur.execute(f"DELETE FROM {SCHEMA}.{table} WHERE {pk} = ANY(%s)", (keys,))
            for cls, table, _ in TABLES:  # parents first
                rows = grouped.get(cls)
                if not rows:
                    continue
                columns = [c for c in self._columns[cls] if c in existing[table]]
                getter = operator.attrgetter(*columns)
                with cur.copy(f"COPY {SCHEMA}.{table} ({', '.join(columns)}) FROM STDIN") as copy:
                    for row in rows:
                        copy.write_row(getter(row))
                written[table] = len(rows)

            applied: list[tuple] = []
            if batch_no is not None:
                self._store_changes(cur, batch_no, changes)
                applied = self._apply_changes(cur, batch_no, existing)
                written["changes_applied"] = len(applied)
                if window is not None:
                    cur.execute(
                        "INSERT INTO sim.batches (batch_no, window_start, window_end) "
                        "VALUES (%s, %s, %s) ON CONFLICT (batch_no) DO UPDATE SET "
                        "window_start = EXCLUDED.window_start, window_end = EXCLUDED.window_end, "
                        "loaded_at = now()",
                        (batch_no, *window),
                    )
            if refresh_as_of is not None:
                self._refresh_snapshots(cur, grouped, refresh_as_of, applied)
        return written

    def _store_changes(
        self, cur: psycopg.Cursor, batch_no: int, changes: Sequence[SourceChange]
    ) -> None:
        cur.execute("DELETE FROM sim.changes WHERE origin_batch = %s", (batch_no,))
        if not changes:
            return
        columns = "problem, table_name, pk, op, origin_batch, apply_batch, effective_at, payload"
        with cur.copy(f"COPY sim.changes ({columns}) FROM STDIN") as copy:
            for c in changes:
                table, pk = TABLE_OF[type(c.record)]
                copy.write_row(
                    (
                        c.problem,
                        table,
                        getattr(c.record, pk),
                        c.op,
                        c.origin_batch,
                        c.apply_batch,
                        c.effective_at,
                        payload(c.record),
                    )
                )

    @staticmethod
    def _existing_columns(cur: psycopg.Cursor) -> dict[str, set[str]]:
        cur.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = %s",
            (SCHEMA,),
        )
        existing: dict[str, set[str]] = defaultdict(set)
        for table, column in cur.fetchall():
            existing[table].add(column)
        return existing

    def _apply_changes(
        self, cur: psycopg.Cursor, batch_no: int, existing: dict[str, set[str]]
    ) -> list[tuple]:
        """Upsert the rows changed in ``batch_no`` (parents first), keeping their
        planned updated_at. Returns (table, restaurant_id, rider_id) per change."""
        cur.execute("SELECT set_config('app.preserve_updated_at', 'on', true)")
        for cls, table, pk in TABLES:
            columns = [c for c in self._columns[cls] if c in existing[table]]
            others = [c for c in columns if c != pk]
            cur.execute(
                f"""
                INSERT INTO {SCHEMA}.{table} ({", ".join(columns)})
                SELECT {", ".join(f"r.{c}" for c in columns)}
                  FROM sim.changes c
                 CROSS JOIN LATERAL jsonb_populate_record(NULL::{SCHEMA}.{table}, c.payload) r
                 WHERE c.apply_batch = %s AND c.table_name = %s AND c.op = 'upsert'
                ON CONFLICT ({pk}) DO UPDATE
                   SET ({", ".join(others)}) = ROW({", ".join(f"EXCLUDED.{c}" for c in others)})
                """,
                (batch_no, table),
            )
        cur.execute(
            """
            SELECT table_name, (payload->>'restaurant_id')::bigint, (payload->>'rider_id')::bigint
              FROM sim.changes WHERE apply_batch = %s
            """,
            (batch_no,),
        )
        return cur.fetchall()

    @staticmethod
    def _refresh_snapshots(
        cur: psycopg.Cursor, grouped: dict[type, list], as_of: datetime, applied: list[tuple]
    ) -> None:
        reviews: Sequence[Review] = grouped.get(Review, [])
        deliveries: Sequence[Delivery] = grouped.get(Delivery, [])
        restaurant_ids = {r.restaurant_id for r in reviews if r.restaurant_id}
        rider_ids = {d.rider_id for d in deliveries if d.rider_id}
        for table, restaurant_id, rider_id in applied:
            if table == "reviews" and restaurant_id:
                restaurant_ids.add(restaurant_id)
            if table == "deliveries" and rider_id:
                rider_ids.add(rider_id)
        params = {
            "as_of": as_of,
            "restaurant_ids": sorted(restaurant_ids),
            "rider_ids": sorted(rider_ids),
        }
        for statement in _REFRESH_SQL:
            cur.execute(statement, params)

    # ------------------------------------------------------------- maintenance

    def truncate_all(self) -> None:
        tables = ", ".join(f"{SCHEMA}.{t}" for t in reversed(TABLE_NAMES))
        with self._conn.transaction():
            self._conn.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
            self._conn.execute(f"TRUNCATE {', '.join(SIM_TABLES)} RESTART IDENTITY")
            for statement in SCHEMA_RELEASE_UNDO:
                self._conn.execute(statement)

    def table_counts(self) -> dict[str, int]:
        counts = {}
        with self._conn.transaction(), self._conn.cursor() as cur:
            for table in TABLE_NAMES:
                cur.execute(f"SELECT count(*) FROM {SCHEMA}.{table}")
                counts[table] = cur.fetchone()[0]
        return counts

    def has_data(self) -> bool:
        return any(self.table_counts().values())

    def sync_identity_sequences(self) -> None:
        """Move each identity sequence past the generated IDs, so the application
        (or a test) can insert new rows without an explicit ID afterwards."""
        with self._conn.transaction(), self._conn.cursor() as cur:
            for _, table, pk in TABLES:
                cur.execute("SELECT pg_get_serial_sequence(%s, %s)", (f"{SCHEMA}.{table}", pk))
                sequence = cur.fetchone()[0]
                if sequence is None:  # natural keys (countries) have no sequence
                    continue
                cur.execute(
                    f"SELECT setval(%s, COALESCE(max({pk}), 1), max({pk}) IS NOT NULL) "
                    f"FROM {SCHEMA}.{table}",
                    (sequence,),
                )
