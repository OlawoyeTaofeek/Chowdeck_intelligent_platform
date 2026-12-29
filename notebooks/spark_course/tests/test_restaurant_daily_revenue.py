"""Unit tests for the pure parts of the job: tiny hand-made inputs, exact expected outputs.

Run:  python -m pytest -q notebooks/spark_course/tests   (Spark Connect must be up)
"""

from datetime import date, datetime
from decimal import Decimal

import pytest
import restaurant_daily_revenue as job

SCHEMA = ("order_id BIGINT, restaurant_id BIGINT, order_status STRING, total_amount DECIMAL(12,2), "
          "vendor_commission_amount DECIMAL(12,2), ordered_at TIMESTAMP")


def rows(df):
    """DataFrame -> list of dicts sorted by key, so tests don't depend on partition order."""
    return sorted((r.asDict() for r in df.collect()), key=lambda d: (d["order_date"], d["restaurant_id"]))


def test_transform_counts_and_revenue(spark):
    orders = spark.createDataFrame([
        (1, 10, "delivered", Decimal("100.00"), Decimal("15.00"), datetime(2026, 11, 1, 9, 0)),
        (2, 10, "delivered", Decimal("50.00"), Decimal("7.50"), datetime(2026, 11, 1, 20, 0)),
        (3, 10, "cancelled", Decimal("80.00"), Decimal("0.00"), datetime(2026, 11, 1, 21, 0)),
        (4, 20, "delivered", Decimal("70.00"), Decimal("10.50"), datetime(2026, 11, 2, 12, 0)),
    ], SCHEMA)

    out = rows(job.transform(orders))

    assert out == [
        {"order_date": date(2026, 11, 1), "restaurant_id": 10, "orders": 3, "delivered_orders": 2,
         "cancelled_orders": 1, "delivered_gmv": Decimal("150.00"), "commission": Decimal("22.50"),
         "cancel_rate": 0.3333},
        {"order_date": date(2026, 11, 2), "restaurant_id": 20, "orders": 1, "delivered_orders": 1,
         "cancelled_orders": 0, "delivered_gmv": Decimal("70.00"), "commission": Decimal("10.50"),
         "cancel_rate": 0.0},
    ]


def test_transform_restaurant_with_no_deliveries_has_zero_gmv_not_null(spark):
    orders = spark.createDataFrame(
        [(1, 30, "cancelled", Decimal("90.00"), Decimal("0.00"), datetime(2026, 11, 3, 8, 0))], SCHEMA)

    (out,) = rows(job.transform(orders))

    assert out["delivered_gmv"] == Decimal("0.00")
    assert out["cancel_rate"] == 1.0


def test_validate_rejects_duplicate_keys(spark):
    orders = spark.createDataFrame(
        [(1, 10, "delivered", Decimal("1.00"), Decimal("0.10"), datetime(2026, 11, 1, 9, 0))], SCHEMA)
    daily = job.transform(orders)

    with pytest.raises(job.DataQualityError, match="duplicate_keys"):
        job.validate(daily.unionByName(daily))


def test_validate_passes_and_returns_metrics(spark):
    orders = spark.createDataFrame(
        [(1, 10, "delivered", Decimal("1.00"), Decimal("0.10"), datetime(2026, 11, 1, 9, 0))], SCHEMA)

    metrics = job.validate(job.transform(orders))

    assert metrics["rows"] == 1 and metrics["null_keys"] == 0


def test_parse_args_rejects_reversed_dates():
    with pytest.raises(SystemExit):
        job.parse_args(["--start", "2026-11-07", "--end", "2026-11-01"])


def test_parse_args_rejects_huge_ranges():
    with pytest.raises(SystemExit):
        job.parse_args(["--start", "2020-01-01", "--end", "2026-11-01"])
