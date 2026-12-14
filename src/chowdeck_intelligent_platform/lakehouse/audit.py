"""Audit: did the pipeline survive the problems the generator injected?

The answer key is sim.changes in Postgres (migration 014). For each problem we
compare the row Postgres holds NOW with the row bronze holds (same updated_at):

    reconcile        row counts per table, Postgres vs bronze
    order_lifecycle  rows that changed in a later week (complete, refund, review)
    late_arrival     orders synced 1-2 weeks late: in bronze, in their old month
    duplicate_order  double-tapped twin orders: both in bronze (silver flags them)
    backfill         commission re-rated on a past window: bronze has the corrected rows
    schema_release   orders.rider_tip: in bronze, with as many non-null values as Postgres

Run after ingest + bronze:  make audit
Exit code 1 if any check FAILs.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass

import psycopg
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from chowdeck_intelligent_platform.databases.database import get_database_settings
from chowdeck_intelligent_platform.ingestion.tables import get_tables
from chowdeck_intelligent_platform.lakehouse.bronze import bronze_table, get_spark
from chowdeck_intelligent_platform.utils.logging import configure_logging

logger = logging.getLogger(__name__)

TABLES = {t.name: t for t in get_tables()}
PRIMARY_KEYS = {name: t.primary_key for name, t in TABLES.items()}


@dataclass
class Check:
    name: str
    scope: str
    expected: int
    found: int
    status: str
    note: str = ""


def _postgres_counts(cur: psycopg.Cursor) -> dict[str, int]:
    counts = {}
    for table in PRIMARY_KEYS:
        cur.execute(f"SELECT count(*) FROM app.{table}")
        counts[table] = cur.fetchone()[0]
    return counts


PROBLEMS = ("order_lifecycle", "late_arrival", "duplicate_order", "backfill")


def _changed_rows(cur: psycopg.Cursor, problem: str) -> dict[str, list[tuple]]:
    """table -> [(pk, updated_at in epoch micros)] of the rows the problem touched, as
    Postgres holds them now (only changes already applied)."""
    cur.execute(
        "SELECT DISTINCT table_name, pk FROM sim.changes "
        "WHERE problem = %s AND apply_batch <= (SELECT max(batch_no) FROM sim.batches)",
        (problem,),
    )
    keys: dict[str, list[int]] = {}
    for table, pk in cur.fetchall():
        keys.setdefault(table, []).append(pk)

    rows: dict[str, list[tuple]] = {}
    for table, pks in keys.items():
        pk_col = PRIMARY_KEYS[table]
        cur.execute(
            f"SELECT {pk_col}, (extract(epoch FROM updated_at) * 1000000)::bigint "
            f"FROM app.{table} WHERE {pk_col} = ANY(%s)",
            (pks,),
        )
        rows[table] = cur.fetchall()
    return rows


def _compare(spark: SparkSession, problem: str, rows: dict[str, list[tuple]]) -> list[Check]:
    """For each table: how many of the touched rows bronze holds in their current version."""
    checks = []
    for table, expected_rows in sorted(rows.items()):
        pk = PRIMARY_KEYS[table]
        truth = spark.createDataFrame(expected_rows, f"{pk} long, pg_ts long")
        bronze = spark.table(bronze_table(TABLES[table])).select(
            pk, F.unix_micros("updated_at").alias("b_ts")
        )
        joined = truth.join(bronze, pk, "left")
        same = joined.filter(F.col("pg_ts") == F.col("b_ts")).count()
        missing = joined.filter(F.col("b_ts").isNull()).count()
        status = "PASS" if same == len(expected_rows) else "FAIL"
        note = f"{missing} not in bronze" if missing else ""
        if status == "FAIL" and not note:
            note = f"{len(expected_rows) - same} stale in bronze"
        checks.append(Check(problem, table, len(expected_rows), same, status, note))
    return checks


def _schema_check(spark: SparkSession, cur: psycopg.Cursor) -> Check:
    cur.execute(
        "SELECT count(*) FROM information_schema.columns "
        "WHERE table_schema = 'app' AND table_name = 'orders' AND column_name = 'rider_tip'"
    )
    if not cur.fetchone()[0]:
        return Check("schema_release", "orders.rider_tip", 0, 0, "PASS", "not released yet")
    cur.execute("SELECT count(rider_tip) FROM app.orders")
    expected = cur.fetchone()[0]
    bronze = spark.table(bronze_table(TABLES["orders"]))
    if "rider_tip" not in bronze.columns:
        return Check("schema_release", "orders.rider_tip", expected, 0, "FAIL", "no column")
    found = bronze.filter(F.col("rider_tip").isNotNull()).count()
    return Check(
        "schema_release",
        "orders.rider_tip",
        expected,
        found,
        "PASS" if found == expected else "FAIL",
        "non-null values",
    )


def run() -> list[Check]:
    settings = get_database_settings()
    spark = get_spark()
    try:
        with psycopg.connect(settings.dsn) as conn, conn.cursor() as cur:
            pg_counts = _postgres_counts(cur)
            touched = {problem: _changed_rows(cur, problem) for problem in PROBLEMS}
            checks = []
            for table, expected in pg_counts.items():
                found = spark.table(bronze_table(TABLES[table])).count()
                status = "PASS" if found == expected else "FAIL"
                checks.append(Check("reconcile", table, expected, found, status))
            for problem, rows in touched.items():
                checks += _compare(spark, problem, rows)
            checks.append(_schema_check(spark, cur))
        return checks
    finally:
        spark.stop()


def report(checks: list[Check]) -> str:
    lines = [f"{'check':<16} {'table':<30} {'expected':>9} {'in bronze':>9}  status  note"]
    for c in checks:
        lines.append(
            f"{c.name:<16} {c.scope:<30} {c.expected:>9,} {c.found:>9,}  {c.status:<6}  {c.note}"
        )
    failed = sum(c.status == "FAIL" for c in checks)
    lines.append(f"\n{len(checks)} checks, {failed} failed")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    configure_logging()
    checks = run()
    print(report(checks))
    return 1 if any(c.status == "FAIL" for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
