"""Daily restaurant revenue: lakehouse.bronze.orders -> Parquet mart partitioned by order_date.

One row per (order_date, restaurant_id): orders, delivered and cancelled counts, delivered GMV,
commission, cancel rate. Re-running a date range replaces exactly those order_date partitions
(dynamic partition overwrite), so the job is idempotent and safe to retry or backfill.

Run on Spark Connect (needs SPARK_REMOTE, e.g. sc://127.0.0.1:15002):
    python spark_course/jobs/restaurant_daily_revenue.py --start 2026-11-01 --end 2026-11-07
Run as a classic application (no SPARK_REMOTE in the environment):
    spark-submit --master spark://spark-master:7077 restaurant_daily_revenue.py --start ... --end ...

Exit codes: 0 success | 1 data-quality failure (nothing written) | 2 bad arguments or unexpected error.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, timedelta

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

log = logging.getLogger("restaurant_daily_revenue")

DEFAULT_SOURCE = "lakehouse.bronze.orders"
DEFAULT_TARGET = "s3a://landing/_spark_course/marts/restaurant_daily_revenue"
MAX_DAYS = 92  # a guard: a typo in --start must not reprocess years of data
SOURCE_COLUMNS = ["order_id", "restaurant_id", "order_status", "total_amount", "vendor_commission_amount", "ordered_at"]


class DataQualityError(Exception):
    """The output broke a rule; nothing was written."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Command-line arguments; dates are inclusive."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--start", type=date.fromisoformat, required=True, help="first order date, YYYY-MM-DD")
    p.add_argument("--end", type=date.fromisoformat, required=True, help="last order date (inclusive)")
    p.add_argument("--source", default=DEFAULT_SOURCE)
    p.add_argument("--target", default=DEFAULT_TARGET)
    args = p.parse_args(argv)
    if args.end < args.start:
        p.error("--end is before --start")
    if (args.end - args.start).days + 1 > MAX_DAYS:
        p.error(f"date range longer than {MAX_DAYS} days")
    return args


def get_spark(app_name: str) -> SparkSession:
    """Spark Connect if SPARK_REMOTE is set, otherwise a classic session (spark-submit)."""
    remote = os.environ.get("SPARK_REMOTE")
    if remote:
        return SparkSession.builder.remote(remote).getOrCreate()
    return SparkSession.builder.appName(app_name).getOrCreate()


def extract(spark: SparkSession, source: str, start: date, end: date) -> DataFrame:
    """Only the needed columns and dates: [start, end + 1 day) on ordered_at (pushed into the scan)."""
    lower = F.lit(start.isoformat()).cast("timestamp")
    upper = F.lit((end + timedelta(days=1)).isoformat()).cast("timestamp")
    return (spark.table(source)
                 .filter((F.col("ordered_at") >= lower) & (F.col("ordered_at") < upper))
                 .select(*SOURCE_COLUMNS))


def transform(orders: DataFrame) -> DataFrame:
    """Pure function: orders in, one row per (order_date, restaurant_id) out. Unit-tested."""
    delivered = F.col("order_status") == "delivered"
    zero = F.lit(0).cast("decimal(22,2)")
    return (orders
            .withColumn("order_date", F.to_date("ordered_at"))
            .groupBy("order_date", "restaurant_id")
            .agg(F.count("*").alias("orders"),
                 F.count_if(delivered).alias("delivered_orders"),
                 F.count_if(F.col("order_status") == "cancelled").alias("cancelled_orders"),
                 F.coalesce(F.sum(F.when(delivered, F.col("total_amount"))), zero).alias("delivered_gmv"),
                 F.coalesce(F.sum(F.when(delivered, F.col("vendor_commission_amount"))), zero).alias("commission"))
            .withColumn("cancel_rate", F.round(F.col("cancelled_orders") / F.col("orders"), 4)))


def validate(daily: DataFrame) -> dict[str, int]:
    """Check the output in ONE pass; raise DataQualityError if a rule is broken."""
    m = daily.agg(
        F.count("*").alias("rows"),
        F.count_if(F.col("order_date").isNull() | F.col("restaurant_id").isNull()).alias("null_keys"),
        F.count_if(F.col("delivered_gmv") < 0).alias("negative_gmv"),
        F.count_if(F.col("delivered_orders") > F.col("orders")).alias("impossible_counts"),
        F.countDistinct("order_date", "restaurant_id").alias("distinct_keys"),
    ).first().asDict()
    problems = [k for k in ("null_keys", "negative_gmv", "impossible_counts") if m[k]]
    if m["rows"] != m["distinct_keys"]:
        problems.append("duplicate_keys")
    if problems:
        raise DataQualityError(f"failed rules: {problems} metrics={m}")
    return m


def load(daily: DataFrame, target: str) -> None:
    """Replace only the order_date partitions present in `daily`; one file per date."""
    (daily.repartition("order_date")
          .write.mode("overwrite")
          .option("partitionOverwriteMode", "dynamic")
          .partitionBy("order_date")
          .parquet(target))


def run(spark: SparkSession, args: argparse.Namespace) -> dict[str, int]:
    """Extract -> transform -> validate -> load. Returns the metrics."""
    daily = transform(extract(spark, args.source, args.start, args.end)).cache()  # used by validate AND load
    try:
        metrics = validate(daily)
        if metrics["rows"]:
            load(daily, args.target)
        return metrics
    finally:
        daily.unpersist()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        args = parse_args(argv)
    except SystemExit as exc:  # argparse exits with 2 on bad arguments
        return int(exc.code or 0)
    started = time.perf_counter()
    spark = get_spark("restaurant_daily_revenue")
    try:
        metrics = run(spark, args)
        log.info("OK %s..%s -> %s | %s | %.1fs", args.start, args.end, args.target, metrics,
                 time.perf_counter() - started)
        return 0
    except DataQualityError as exc:
        log.error("DATA QUALITY: %s", exc)
        return 1
    except Exception:
        log.exception("job failed")
        return 2
    finally:
        spark.stop()


if __name__ == "__main__":
    sys.exit(main())
