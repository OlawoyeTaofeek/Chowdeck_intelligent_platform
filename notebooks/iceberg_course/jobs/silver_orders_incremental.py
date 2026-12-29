"""Incremental bronze -> silver job for orders, published with Write-Audit-Publish.

    spark-submit .../silver_orders_incremental.py [--source T] [--target T] [--run-id ID]

What it does (Part 17 of notebooks/004_iceberg_with_spark.ipynb):

1. Read the WATERMARK (the newest bronze `updated_at` already loaded) from the
   summary of the last snapshot on silver's main branch. No separate state table:
   the table remembers its own progress, atomically with the data.
2. Extract bronze rows with `updated_at > watermark`; keep the latest version per order.
3. Create a branch `audit_<run_id>` and MERGE the batch into it (WAP). Readers of
   main see nothing yet. The commit carries the new watermark in its summary.
4. Validate the branch: unique keys, no null keys, no negative money, no lost rows.
5. Publish: fast-forward main to the branch, drop the branch.

The watermark is computed and stored as a STRING by Spark, in the session time zone (UTC):
never round-trip it through a Python datetime, which PySpark converts to the machine's local
time zone (a laptop in Lagos and a container in UTC would disagree by an hour).

Re-running with no new bronze data is a no-op (exit 0). A failed validation leaves
main untouched; the branch is kept for debugging and expires on its own (RETAIN).
Any other failure drops the branch, so an orchestrator retry with the same run id works.

Exit codes: 0 = success or nothing to do, 1 = failed (data quality or runtime), 2 = bad arguments.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

log = logging.getLogger("silver_orders_incremental")

WATERMARK_KEY = "chowdeck.watermark"   # snapshot-summary key holding the watermark
RUN_ID_KEY = "chowdeck.run-id"
WATERMARK_FORMAT = "yyyy-MM-dd'T'HH:mm:ss.SSSSSS"   # Spark datetime pattern, UTC session time zone
BRANCH_RETENTION_DAYS = 7              # failed audit branches expire after this

COLUMNS = [
    "order_id", "customer_id", "restaurant_id", "delivery_city", "order_status", "payment_status",
    "currency", "subtotal", "delivery_fee", "service_charge", "vat_amount", "discount_amount",
    "total_amount", "ordered_at", "updated_at",
]

TARGET_DDL = """
CREATE TABLE IF NOT EXISTS {target} (
    order_id         BIGINT NOT NULL,
    customer_id      BIGINT,
    restaurant_id    BIGINT,
    delivery_city    STRING,
    order_status     STRING,
    payment_status   STRING,
    currency         STRING,
    subtotal         DECIMAL(12,2),
    delivery_fee     DECIMAL(12,2),
    service_charge   DECIMAL(12,2),
    vat_amount       DECIMAL(12,2),
    discount_amount  DECIMAL(12,2),
    total_amount     DECIMAL(12,2),
    ordered_at       TIMESTAMP,
    updated_at       TIMESTAMP,
    _loaded_at       TIMESTAMP)
USING iceberg
PARTITIONED BY (months(ordered_at))
TBLPROPERTIES (
    'format-version'                          = '2',
    'write.merge.mode'                        = 'merge-on-read',
    'write.update.mode'                       = 'merge-on-read',
    'write.delete.mode'                       = 'merge-on-read',
    'write.distribution-mode'                 = 'hash',
    'write.parquet.compression-codec'         = 'zstd',
    'write.wap.enabled'                       = 'true',
    'write.metadata.delete-after-commit.enabled' = 'true',
    'write.metadata.previous-versions-max'    = '50',
    'history.expire.max-snapshot-age-ms'      = '604800000')
"""


class DataQualityError(Exception):
    """The audited branch broke a rule; main was not changed."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--source", default="lakehouse.bronze.orders")
    p.add_argument("--target", default="lakehouse.iceberg_course.silver_orders")
    p.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    args = p.parse_args(argv)
    if args.source == args.target:
        p.error("--source and --target must be different tables")
    if not args.run_id.replace("_", "").isalnum():
        p.error("--run-id may contain only letters, digits and underscores (it becomes a branch name)")
    return args


def get_spark(app_name: str = "silver_orders_incremental") -> SparkSession:
    """Spark Connect when SPARK_REMOTE is set (notebook, tests), classic spark-submit otherwise."""
    if os.environ.get("SPARK_REMOTE"):
        return SparkSession.builder.remote(os.environ["SPARK_REMOTE"]).getOrCreate()
    return SparkSession.builder.appName(app_name).getOrCreate()


def ensure_target(spark: SparkSession, target: str) -> None:
    spark.sql(TARGET_DDL.format(target=target))


def read_watermark(spark: SparkSession, target: str) -> str | None:
    """Newest watermark among snapshots that are ancestors of main (unpublished branches don't count)."""
    rows = spark.sql(f"""
        SELECT s.summary['{WATERMARK_KEY}'] AS wm
        FROM {target}.snapshots s
        JOIN {target}.history h ON s.snapshot_id = h.snapshot_id
        WHERE h.is_current_ancestor AND s.summary['{WATERMARK_KEY}'] IS NOT NULL
        ORDER BY s.committed_at DESC
        LIMIT 1""").collect()
    return rows[0]["wm"] if rows else None


def extract(spark: SparkSession, source: str, watermark: str | None) -> DataFrame:
    """Bronze rows changed after the watermark; the latest version of each order wins."""
    df = spark.table(source).select(*COLUMNS)
    if watermark is not None:
        df = df.filter(F.col("updated_at") > F.to_timestamp(F.lit(watermark)))
    latest = Window.partitionBy("order_id").orderBy(F.col("updated_at").desc())
    return (df.filter(F.col("order_id").isNotNull())
              .withColumn("_rn", F.row_number().over(latest))
              .filter("_rn = 1").drop("_rn")
              .withColumn("_loaded_at", F.current_timestamp()))


def merge_into_branch(spark: SparkSession, batch: DataFrame, target: str, branch: str,
                      new_watermark: str, run_id: str) -> None:
    """MERGE the batch into `branch` (WAP); the commit records the new watermark."""
    spark.sql(f"ALTER TABLE {target} CREATE BRANCH {branch} RETAIN {BRANCH_RETENTION_DAYS} DAYS")
    batch.createOrReplaceTempView("silver_orders_batch")
    confs = {
        "spark.wap.branch": branch,
        f"spark.sql.iceberg.snapshot-property.{WATERMARK_KEY}": new_watermark,
        f"spark.sql.iceberg.snapshot-property.{RUN_ID_KEY}": run_id,
    }
    try:
        for k, v in confs.items():
            spark.conf.set(k, v)
        spark.sql(f"""
            MERGE INTO {target} t
            USING silver_orders_batch s
            ON t.order_id = s.order_id
            WHEN MATCHED AND s.updated_at > t.updated_at THEN UPDATE SET *
            WHEN NOT MATCHED THEN INSERT *""")
    finally:
        for k in confs:
            spark.conf.unset(k)


def validate(spark: SparkSession, target: str, branch: str, rows_before: int) -> dict:
    """One pass over the branch. Raise DataQualityError if a rule is broken."""
    m = spark.sql(f"""
        SELECT count(*)                                         AS rows,
               count(*) - count(DISTINCT order_id)              AS duplicate_keys,
               count_if(order_id IS NULL)                       AS null_keys,
               count_if(total_amount < 0)                       AS negative_totals,
               count_if(ordered_at IS NULL)                     AS null_ordered_at
        FROM {target} VERSION AS OF '{branch}'""").first().asDict()
    problems = {k: v for k, v in m.items() if k != "rows" and v}
    if m["rows"] < rows_before:
        problems["lost_rows"] = rows_before - m["rows"]
    if problems:
        raise DataQualityError(f"branch {branch} failed: {problems} metrics={m}")
    return m


def run(spark: SparkSession, source: str, target: str, run_id: str) -> dict:
    """The whole job. Returns metrics; raises on failure."""
    spark.conf.set("spark.sql.session.timeZone", "UTC")    # watermark strings are UTC
    ensure_target(spark, target)
    watermark = read_watermark(spark, target)
    batch = extract(spark, source, watermark).cache()
    try:
        stats = batch.agg(F.count("*").alias("n"),
                          F.date_format(F.max("updated_at"), WATERMARK_FORMAT).alias("max_updated")).first()
        log.info("watermark=%s batch_rows=%s", watermark, stats["n"])
        if stats["n"] == 0:
            return {"status": "nothing_to_do", "watermark": watermark, "batch_rows": 0}

        branch = f"audit_{run_id}"
        rows_before = spark.table(target).count()
        try:
            merge_into_branch(spark, batch, target, branch, stats["max_updated"], run_id)
            metrics = validate(spark, target, branch, rows_before)
            spark.sql(f"CALL lakehouse.system.fast_forward('{target}', 'main', '{branch}')")
        except DataQualityError:
            raise                                     # keep the branch: it is the evidence (expires after RETAIN)
        except Exception:
            # transient / technical failure (conflict, network...): nothing worth keeping, and a retry
            # of the same run_id must be able to create the branch again
            spark.sql(f"ALTER TABLE {target} DROP BRANCH IF EXISTS {branch}")
            raise
        spark.sql(f"ALTER TABLE {target} DROP BRANCH {branch}")
        return {"status": "published", "watermark": stats["max_updated"], "batch_rows": stats["n"], **metrics}
    finally:
        batch.unpersist()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        args = parse_args(argv)
    except SystemExit as exc:          # argparse exits with 2 on bad input
        return int(exc.code or 0)
    spark = get_spark()
    try:
        result = run(spark, args.source, args.target, args.run_id)
        log.info("result: %s", result)
        return 0
    except DataQualityError as exc:
        log.error("DATA QUALITY: %s", exc)
        return 1
    except Exception:
        log.exception("job failed")
        return 1
    finally:
        if not os.environ.get("SPARK_REMOTE"):
            spark.stop()


if __name__ == "__main__":
    sys.exit(main())
