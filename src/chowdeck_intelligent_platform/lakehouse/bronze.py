"""Landing (Parquet files from dlt) -> Iceberg bronze tables. Idempotent per (table, load_id).

    s3a://landing/app/<table>/<load_id>.<file_id>.parquet   (append-only, every version)
        --Spark-->  lakehouse.bronze.<table>                 (one row per primary key, latest version)

Per table, per run:
    1. FIND NEW BATCHES   completed load_ids (landing/app/_dlt_loads) minus the ones already
                          in lakehouse.bronze._ingestion_log for this table
    2. READ               only the files of those load_ids
    3. DEDUPE             one row per primary key: the newest `updated_at` wins
    4. ADD METADATA       _source_load_id, _ingested_at; drop dlt's own columns
    5. CREATE IF MISSING  the Iceberg table (facts are partitioned by month)
    6. EVOLVE SCHEMA      add columns that are new in the batch
    7. MERGE              on the primary key; never let an older version overwrite a newer one
    8. LOG                record (table, load_id, rows) in the log, LAST

Bronze is "the source, as tables": no renaming, no cleaning, no business rules (that is silver).
PII stays raw here (restricted layer); silver masks it.

Run (needs `make up-spark`; talks to the Spark Connect server):
    python -m chowdeck_intelligent_platform.lakehouse.bronze                  # all tables
    python -m chowdeck_intelligent_platform.lakehouse.bronze --tables orders  # some tables

Facts checked 2026-12-11 (look again if dlt is upgraded):
- landing/app/_dlt_loads/ holds one JSONL file per load, e.g.
      chowdeck_app__1796856797.749782.jsonl
      {"load_id": "1796856797.749782", "schema_name": "chowdeck_app", "status": 0,
       "inserted_at": "2026-12-09T22:53:23+00:00", "schema_version_hash": "..."}
  status 0 = the load completed. A load appears here only AFTER all its files were written.
- Data files are named <load_id>.<file_id>.parquet, and each row has a `_dlt_load_id` column.
- Spark reads landing with s3a:// (configured in spark-defaults.conf), NOT s3://.
- Spark types from landing: timestamptz -> timestamp, numeric(p,s) -> decimal(p,s).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from pyspark.errors import AnalysisException
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.functions.partitioning import months
from pyspark.sql.types import DataType, DecimalType

from chowdeck_intelligent_platform.ingestion.tables import SourceTable, get_tables
from chowdeck_intelligent_platform.utils.logging import configure_logging

SPARK_REMOTE = os.getenv("SPARK_REMOTE", "sc://127.0.0.1:15002")
LANDING = "s3a://landing/app"
CATALOG = "lakehouse"
NAMESPACE = "bronze"
LOG_TABLE = f"{CATALOG}.{NAMESPACE}._ingestion_log"

# Big, growing tables get monthly partitions on an immutable column; small tables are not
# partitioned (small-files problem). See docs/decisions/004.
PARTITIONED_TABLES: dict[str, str] = {
    "orders": "created_at",
    "order_items": "created_at",
    "payments": "created_at",
    "deliveries": "created_at",
}

# A fixed name, not __name__: under `python -m` __name__ is "__main__" (see ingestion/pipeline.py).
log = logging.getLogger("chowdeck_intelligent_platform.lakehouse.bronze")


def get_spark() -> SparkSession:
    """Connect to the Spark Connect server (the app name is fixed by the server)."""
    return SparkSession.builder.remote(SPARK_REMOTE).getOrCreate()


def bronze_table(table: SourceTable) -> str:
    """Fully qualified bronze table name, e.g. lakehouse.bronze.orders."""
    return f"{CATALOG}.{NAMESPACE}.{table.name}"


def ensure_log_table(spark: SparkSession) -> None:
    """Create the bronze namespace and the ingestion log table if they do not exist.

    One row per (table, load_id) merged into bronze. load_id is a STRING: it looks like a
    number (1796856797.749782) but is an identifier; as a float it could lose digits and stop
    matching the landing file names and _dlt_load_id.
    """
    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {CATALOG}.{NAMESPACE}")
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {LOG_TABLE} (
            table_name  STRING    COMMENT 'Bronze table the batch was merged into',
            load_id     STRING    COMMENT 'dlt load_id (landing file prefix)',
            row_count   BIGINT    COMMENT 'Rows merged after deduplication',
            finished_at TIMESTAMP COMMENT 'When the merge finished (UTC)'
        )
        USING iceberg
        TBLPROPERTIES (
            'format-version'                    = '2',
            'write.format.default'              = 'parquet',
            'write.parquet.compression-codec'   = 'zstd',
            'write.metadata.delete-after-commit.enabled' = 'true',
            'write.metadata.previous-versions-max'       = '20'
        )
        COMMENT 'Which dlt load_ids were merged into which bronze table'
        """
    )


DLT_LOADS_SCHEMA = "load_id STRING, schema_name STRING, status BIGINT, inserted_at STRING, schema_version_hash STRING"


def completed_load_ids(spark: SparkSession) -> list[str]:
    """All load_ids dlt finished (status 0), oldest first. [] on the first ever run.

    dlt writes a load to _dlt_loads only after all its files are in landing, so a
    half-written load is never returned.
    """
    try:
        loads = spark.read.schema(DLT_LOADS_SCHEMA).json(f"{LANDING}/_dlt_loads/")
        rows = (
            loads.filter((F.col("status") == 0) & (F.col("schema_name") == "chowdeck_app"))
            .select("load_id")
            .orderBy("load_id")
            .collect()  # the action: the path is checked HERE, inside the try
        )
    except AnalysisException as exc:
        if "PATH_NOT_FOUND" not in str(exc):
            raise  # any other analysis error is a real problem: don't hide it
        log.info("No completed dlt loads yet (%s/_dlt_loads/ does not exist)", LANDING)
        return []
    return [row.load_id for row in rows]


def processed_load_ids(spark: SparkSession, table: SourceTable) -> set[str]:
    """load_ids already merged into this bronze table (from LOG_TABLE)."""
    if not spark.catalog.tableExists(LOG_TABLE):
        return set()

    df = (
        spark.table(LOG_TABLE)
        .filter(F.col("table_name") == table.name)
        .select("load_id")
    )
    return {row.load_id for row in df.collect()}


def read_batch(spark: SparkSession, table: SourceTable, load_ids: list[str]) -> DataFrame | None:
    """The landing rows of these load_ids for one table, or None if none of them has files for it.

    Reads only the files of these loads, not the whole folder: landing files are named
    <load_id>.<file_id>.parquet, so one brace pattern selects them:
        s3a://landing/app/orders/{1796856876.4671268,1796856897.9750338}.*.parquet
    A load without files for this table (e.g. a `--tables orders` run, seen from `countries`)
    is skipped by the pattern. Only if NO load has files does Spark raise PATH_NOT_FOUND,
    which means "nothing new for this table" and returns None.

    mergeSchema: files from before and after a new source column are combined, so the new
    column is not lost (older rows get null).
    """
    if not load_ids:
        return None

    path = f"{LANDING}/{table.name}/{{{','.join(load_ids)}}}.*.parquet"
    try:
        df = spark.read.option("mergeSchema", "true").parquet(path)
        _ = df.columns  # Spark Connect is lazy: force the path check HERE, inside the try
    except AnalysisException as exc:
        if "PATH_NOT_FOUND" not in str(exc):
            raise  # a real problem (corrupt file, schema conflict): never hide it
        log.info("%s: no landing files in %d new load(s)", table.name, len(load_ids))
        return None
    return df


def dedupe(df: DataFrame, table: SourceTable) -> DataFrame:
    """Keep one row per primary key: the newest version.

    Iceberg MERGE fails if two source rows match the same target row, and the
    extract's lookback (lag) re-delivers recent rows across loads. Newest means
    highest cursor; ties go to the latest load, so the result is deterministic.
    _dlt_load_id is compared as a string: same order as numeric while every id
    has 10 digits before the dot, and no float rounding.
    """
    w = Window.partitionBy(table.primary_key).orderBy(
        F.col(table.cursor).desc(),
        F.col("_dlt_load_id").desc(),
    )
    return (
        df.withColumn("_rn", F.row_number().over(w))
          .filter(F.col("_rn") == 1)
          .drop("_rn")
    )


def add_metadata(df: DataFrame) -> DataFrame:
    """Add lineage and freshness columns; drop dlt internals.

    _source_load_id: the dlt load this row version came from (renamed _dlt_load_id).
    _ingested_at:    when bronze wrote the row (UTC, one value per batch).
    Run after dedupe(), which needs _dlt_load_id.
    """
    return (
        df.withColumnRenamed("_dlt_load_id", "_source_load_id")
          .withColumn("_ingested_at", F.current_timestamp())
          .drop("_dlt_id")
    )


def ensure_table(spark: SparkSession, table: SourceTable, df: DataFrame) -> bool:
    """Create the bronze table empty if missing; returns True if created.

    Empty, so merge() does all the writing and the first run takes the same path as
    every later run. Fact tables: monthly partitions + merge-on-read (cheap nightly MERGE).
    """
    name = bronze_table(table)
    if spark.catalog.tableExists(name):
        return False

    writer = (
        df.limit(0).writeTo(name).using("iceberg")
        .tableProperty("format-version", "2")
        .tableProperty("write.format.default", "parquet")
    )

    partition_col = PARTITIONED_TABLES.get(table.name)
    if partition_col:
        writer = (
            writer.partitionedBy(months(partition_col))
                  .tableProperty("write.merge.mode", "merge-on-read")
                  .tableProperty("write.update.mode", "merge-on-read")
                  .tableProperty("write.delete.mode", "merge-on-read")
        )

    writer.create()
    log.info("%s: created %s", table.name, name)
    return True


def add_new_columns(spark: SparkSession, table: SourceTable, df: DataFrame) -> list[str]:
    """Add batch columns the table lacks; returns their names.

    Metadata-only in Iceberg: no data files are rewritten and old rows read NULL.
    A changed type on an existing column is a contract break, so it raises instead
    of altering anything. Safe widenings (e.g. int into bigint) are allowed.
    """
    name = bronze_table(table)
    existing = {f.name.lower(): f.dataType for f in spark.table(name).schema.fields}

    conflicts = [
        f"{f.name}: table {existing[f.name.lower()].simpleString()}, batch {f.dataType.simpleString()}"
        for f in df.schema.fields
        if f.name.lower() in existing and not _fits(f.dataType, existing[f.name.lower()])
    ]
    if conflicts:
        raise ValueError(f"{name}: column type changed: " + "; ".join(conflicts))

    missing = [(f.name, f.dataType.simpleString()) for f in df.schema.fields
               if f.name.lower() not in existing]
    if not missing:
        return []

    cols = ", ".join(f"`{col}` {dtype}" for col, dtype in missing)
    spark.sql(f"ALTER TABLE {name} ADD COLUMNS ({cols})")
    for col, dtype in missing:
        log.info("%s: added column %s %s", table.name, col, dtype)
    return [col for col, _ in missing]


# Batch types a wider table column takes without loss (Iceberg has no 8/16-bit ints).
_SAFE_WIDENINGS = {
    ("tinyint", "int"), ("smallint", "int"), ("tinyint", "bigint"),
    ("smallint", "bigint"), ("int", "bigint"), ("float", "double"),
}


def _fits(batch: DataType, target: DataType) -> bool:
    """True if a batch column of type `batch` can be written to a `target` column."""
    if batch == target:
        return True
    if isinstance(batch, DecimalType) and isinstance(target, DecimalType):
        return batch.scale == target.scale and batch.precision <= target.precision
    return (batch.simpleString(), target.simpleString()) in _SAFE_WIDENINGS


def merge(spark: SparkSession, table: SourceTable, df: DataFrame) -> None:
    """Upsert the batch into the bronze table, in one atomic Iceberg commit.

    A matched row is updated only if the batch version is the same or newer
    (s.cursor >= t.cursor): replayed or out-of-order loads never move a row back in time,
    and `>=` lets a later load win a tie, as dedupe() decided.
    Column lists come from the batch, not `*`: a table column the batch lacks is kept on
    update and NULL on insert, instead of failing the MERGE.
    """
    name = bronze_table(table)
    view = f"bronze_batch_{table.name}"
    cols = [f"`{c}`" for c in df.columns]
    pk, cursor = f"`{table.primary_key}`", f"`{table.cursor}`"

    sql = f"""
        MERGE INTO {name} t
        USING {view} s
        ON t.{pk} = s.{pk}
        WHEN MATCHED AND s.{cursor} >= t.{cursor} THEN
            UPDATE SET {", ".join(f"t.{c} = s.{c}" for c in cols)}
        WHEN NOT MATCHED THEN
            INSERT ({", ".join(cols)}) VALUES ({", ".join(f"s.{c}" for c in cols)})
    """
    df.createOrReplaceTempView(view)
    try:
        spark.sql(sql)
    finally:
        spark.catalog.dropTempView(view)


LOG_SCHEMA = "table_name STRING, load_id STRING, row_count BIGINT"


def log_load(
    spark: SparkSession, table: SourceTable, load_ids: list[str], rows_per_load: dict[str, int]
) -> None:
    """Record the processed load_ids for this table in LOG_TABLE. Called LAST, after the MERGE.

    One row per load, also for loads that brought 0 rows for this table, so they are not
    looked at again. row_count = rows from that load that won the dedupe and were merged.
    Why last: if the job dies between MERGE and this write, the re-run merges the same batch
    again, which is harmless (see merge). The other order would silently lose a batch.
    """
    rows = [(table.name, load_id, rows_per_load.get(load_id, 0)) for load_id in load_ids]
    (
        spark.createDataFrame(rows, LOG_SCHEMA)
        .withColumn("finished_at", F.current_timestamp())
        .writeTo(LOG_TABLE)
        .append()
    )


def process_table(spark: SparkSession, table: SourceTable, completed: list[str]) -> int:
    """Steps 1-8 for one table. Returns the number of rows merged (0 = nothing new)."""
    done = processed_load_ids(spark, table)
    new = [load_id for load_id in completed if load_id not in done]  # keeps oldest-first order
    if not new:
        log.info("%s: up to date", table.name)
        return 0

    raw = read_batch(spark, table, new)
    if raw is None:  # none of the new loads has files for this table
        log_load(spark, table, new, {})
        return 0

    batch = add_metadata(dedupe(raw, table))
    rows_read = raw.count()
    rows_per_load = {r["_source_load_id"]: r["count"] for r in batch.groupBy("_source_load_id").count().collect()}
    rows = sum(rows_per_load.values())

    ensure_table(spark, table, batch)
    add_new_columns(spark, table, batch)
    merge(spark, table, batch)
    log_load(spark, table, new, rows_per_load)

    log.info(
        "%s: %d new load(s), %d rows read, %d duplicates removed, %d merged",
        table.name, len(new), rows_read, rows_read - rows, rows,
    )
    return rows


def drop_tables(spark: SparkSession, tables: list[SourceTable]) -> None:
    """Forget these tables in bronze: drop the Iceberg tables and their log rows.

    For a rebuild after `ingest --full-refresh`, when the logged load_ids no longer describe
    landing (docs/decisions/003). Only the given source tables are touched; anything else in
    the namespace (experiments, other jobs' tables) stays.
    """
    for table in tables:
        spark.sql(f"DROP TABLE IF EXISTS {bronze_table(table)} PURGE")
    if spark.catalog.tableExists(LOG_TABLE):
        names = ", ".join(f"'{t.name}'" for t in tables)
        spark.sql(f"DELETE FROM {LOG_TABLE} WHERE table_name IN ({names})")
    log.warning("Rebuild: dropped %d bronze table(s) and their log rows", len(tables))


def run(table_names: list[str] | None = None, rebuild: bool = False) -> dict[str, int]:
    """Process the selected tables. Returns rows merged per table.

    rebuild=True first drops the selected bronze tables and their log rows, so everything
    in landing is merged again from scratch.

    A failing table does not stop the others: tables progress independently (each has its
    own log rows), and the failed one is retried on the next run. The run still fails at the
    end, so the exit code and Airflow see it.
    Stops the Spark session when done: from a notebook, call process_table() instead.
    """
    tables = get_tables(table_names)  # a typo fails here, before Spark is touched
    spark = get_spark()
    try:
        ensure_log_table(spark)
        if rebuild:
            drop_tables(spark, tables)
        completed = completed_load_ids(spark)  # once per run: every table sees the same loads
        log.info("%d completed dlt load(s) in landing, %d table(s) to process", len(completed), len(tables))

        merged: dict[str, int] = {}
        failed: list[str] = []
        for table in tables:
            try:
                merged[table.name] = process_table(spark, table, completed)
            except Exception:
                log.exception("%s: FAILED", table.name)
                failed.append(table.name)

        log.info("Merged %d rows into %d table(s)", sum(merged.values()), len(merged))
        if failed:
            raise RuntimeError(f"{len(failed)} table(s) failed: {', '.join(failed)}")
        return merged
    finally:
        spark.stop()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m chowdeck_intelligent_platform.lakehouse.bronze",
        description="Merge new landing loads (dlt Parquet) into the Iceberg bronze tables.",
    )
    parser.add_argument(
        "--tables",
        nargs="+",
        metavar="TABLE",
        help="only these tables (default: all tables in ingestion/tables.py)",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="drop the selected bronze tables and their log rows first, then reload from landing "
        "(after `ingest --full-refresh`)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code: 0 ok, 1 failed.

    Airflow and `make bronze` decide success from this exit code.
    """
    configure_logging()
    args = parse_args(argv)
    try:
        run(table_names=args.tables, rebuild=args.rebuild)
    except Exception:
        log.exception("Bronze failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
