"""Tests for the incremental WAP job, against real (throwaway) Iceberg tables.

Run:  python -m pytest -q notebooks/iceberg_course/tests   (Spark Connect must be up)
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
import silver_orders_incremental as job

BRONZE_SCHEMA = (
    "order_id BIGINT, customer_id BIGINT, restaurant_id BIGINT, delivery_city STRING, order_status STRING, "
    "payment_status STRING, currency STRING, subtotal DECIMAL(12,2), delivery_fee DECIMAL(12,2), "
    "service_charge DECIMAL(12,2), vat_amount DECIMAL(12,2), discount_amount DECIMAL(12,2), "
    "total_amount DECIMAL(12,2), ordered_at TIMESTAMP, updated_at TIMESTAMP")


def order(order_id, status, updated_hour, total="100.00"):
    """One bronze row; only the fields the tests care about vary."""
    d = Decimal
    return (order_id, 1, 10, "Lagos", status, "successful", "NGN", d(total), d("0"), d("0"), d("0"), d("0"),
            d(total), datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc),
            datetime(2026, 11, 1, updated_hour, 0, tzinfo=timezone.utc))   # aware UTC: no local-time shift


def write_bronze(spark, source, rows, mode="append"):
    df = spark.createDataFrame(rows, BRONZE_SCHEMA)
    if mode == "create":
        df.writeTo(source).using("iceberg").createOrReplace()
    else:
        df.writeTo(source).append()


def silver(spark, target):
    return {r["order_id"]: r["order_status"] for r in spark.table(target).collect()}


def branches(spark, target):
    return [r["name"] for r in spark.sql(f"SELECT name FROM {target}.refs WHERE type = 'BRANCH'").collect()]


def test_first_run_loads_latest_version_of_each_order(spark, tables):
    source, target = tables
    write_bronze(spark, source, [order(1, "placed", 9), order(1, "delivered", 10), order(2, "placed", 9)], "create")

    result = job.run(spark, source, target, "r1")

    assert result["status"] == "published" and result["batch_rows"] == 2
    assert silver(spark, target) == {1: "delivered", 2: "placed"}
    assert branches(spark, target) == ["main"]                       # audit branch dropped after publish
    assert job.read_watermark(spark, target) == "2026-11-01T10:00:00.000000"


def test_rerun_without_new_data_is_a_noop(spark, tables):
    source, target = tables
    write_bronze(spark, source, [order(1, "placed", 9)], "create")
    job.run(spark, source, target, "r1")
    snapshots_before = spark.table(f"{target}.snapshots").count()

    result = job.run(spark, source, target, "r2")

    assert result["status"] == "nothing_to_do"
    assert spark.table(f"{target}.snapshots").count() == snapshots_before   # no new commit at all


def test_new_update_is_merged_and_watermark_advances(spark, tables):
    source, target = tables
    write_bronze(spark, source, [order(1, "placed", 9), order(2, "placed", 9)], "create")
    job.run(spark, source, target, "r1")

    write_bronze(spark, source, [order(2, "delivered", 12), order(3, "placed", 12)])
    result = job.run(spark, source, target, "r2")

    assert result["batch_rows"] == 2
    assert silver(spark, target) == {1: "placed", 2: "delivered", 3: "placed"}
    assert job.read_watermark(spark, target) == "2026-11-01T12:00:00.000000"


def test_failed_validation_leaves_main_untouched_and_keeps_branch(spark, tables):
    source, target = tables
    write_bronze(spark, source, [order(1, "placed", 9)], "create")
    job.run(spark, source, target, "r1")
    main_before = spark.sql(f"SELECT snapshot_id FROM {target}.refs WHERE name = 'main'").first()[0]

    write_bronze(spark, source, [order(2, "placed", 13, total="-5.00")])         # breaks a rule
    with pytest.raises(job.DataQualityError, match="negative_totals"):
        job.run(spark, source, target, "r2")

    assert spark.sql(f"SELECT snapshot_id FROM {target}.refs WHERE name = 'main'").first()[0] == main_before
    assert silver(spark, target) == {1: "placed"}                    # readers saw nothing
    assert "audit_r2" in branches(spark, target)                     # kept for debugging
    assert job.read_watermark(spark, target) == "2026-11-01T09:00:00.000000"   # so the next run retries


def test_technical_failure_drops_branch_so_retry_works(spark, tables, monkeypatch):
    source, target = tables
    write_bronze(spark, source, [order(1, "placed", 9)], "create")

    def boom(*args, **kwargs):
        raise RuntimeError("simulated commit conflict")

    monkeypatch.setattr(job, "validate", boom)
    with pytest.raises(RuntimeError):
        job.run(spark, source, target, "r1")
    assert branches(spark, target) == []                             # nothing left behind (table has no main yet)

    monkeypatch.undo()
    assert job.run(spark, source, target, "r1")["status"] == "published"   # same run id retries cleanly


def test_bad_arguments_exit_2():
    assert job.main(["--source", "a.b.c", "--target", "a.b.c"]) == 2
    assert job.main(["--run-id", "bad-id!"]) == 2
