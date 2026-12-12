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

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.errors import AnalysisException
from pyspark.sql import Window
import pyspark.sql.functions as F

from chowdeck_intelligent_platform.ingestion.tables import SourceTable, get_tables

SPARK_REMOTE = os.getenv("SPARK_REMOTE", "sc://127.0.0.1:15002")
LANDING = "s3a://landing/app"
CATALOG = "lakehouse"
NAMESPACE = "bronze"
LOG_TABLE = f"{CATALOG}.{NAMESPACE}._ingestion_log"

# Big, growing tables get monthly partitions; small tables are not partitioned (small-files problem).
# TODO: decide where this belongs. Here as a dict, or as a field on SourceTable in tables.py
#       (one source of truth). Pick the partition column per table (e.g. created_at).
PARTITIONED_TABLES: dict[str, str] = {
    "orders": "created_at",
    "order_items": "created_at",
    "payments": "created_at",
    "deliveries": "created_at",
}

# A fixed name, not __name__: under `python -m` __name__ is "__main__" (see ingestion/pipeline.py).
log = logging.getLogger("chowdeck_intelligent_platform.lakehouse.bronze")


def get_spark() -> SparkSession:
    """Connect to the Spark Connect server.

    TODO: SparkSession.builder.remote(SPARK_REMOTE)... and an app name that shows in the Spark UI
          and in Marquez lineage (e.g. "chowdeck-bronze").
    """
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
        df.columns  # Spark Connect is lazy: force the path check HERE, inside the try
    except AnalysisException as exc:
        if "PATH_NOT_FOUND" not in str(exc):
            raise  # a real problem (corrupt file, schema conflict): never hide it
        log.info("%s: no landing files in %d new load(s)", table.name, len(load_ids))
        return None
    return df


def dedupe(df: DataFrame, table: SourceTable) -> DataFrame:
    """One row per primary key: the newest version.

    TODO: row_number() over a Window partitioned by the primary key,
          ordered by the cursor DESC, then _dlt_load_id DESC (tie-breaker); keep row 1.
    Why: Iceberg MERGE fails if two source rows match the same target row, and the lookback
         (lag) in the extract makes exactly that happen (e.g. order 2814 lands three times).
    """
    w = Window.partitionBy(f"{table.primary_key}").orderBy(
        F.col(f"{table.cursor}").desc(),
        F.col("_dlt_load_id").cast("double").desc()
    )
    deduped_df = (
        df.withColumn("_rn", F.row_number().over(w))
          .filter(F.col("_rn") == 1)
          .drop("_rn")
    )
    return deduped_df
    


def add_metadata(df: DataFrame) -> DataFrame:
    """Bronze metadata columns.

    TODO:
      - _source_load_id  = _dlt_load_id   (which landing batch this version came from)
      - _ingested_at     = current_timestamp()
      - drop the dlt columns (_dlt_load_id, _dlt_id if present)
    """
    raise NotImplementedError


def ensure_table(spark: SparkSession, table: SourceTable, df: DataFrame) -> bool:
    """Create the bronze table from the batch's schema if it does not exist. Returns True if created.

    TODO:
      - spark.catalog.tableExists(...) to check
      - create it EMPTY from df's schema (df.limit(0)), so the MERGE below does all the writing
        and the first run follows exactly the same path as every later run
      - partition by months(<column>) if the table is in PARTITIONED_TABLES
      - table properties: 'format-version'='2'; for partitioned (fact) tables also
        'write.merge.mode'='merge-on-read' (and update/delete modes). Look up why.
    Hint: df.limit(0).writeTo(name).using("iceberg").partitionedBy(F.months(...)).tableProperty(...).create()
    """
    raise NotImplementedError


def add_new_columns(spark: SparkSession, table: SourceTable, df: DataFrame) -> list[str]:
    """Schema evolution: add columns that are in the batch but not yet in the table. Returns them.

    TODO:
      - compare df.columns with spark.table(name).columns
      - ALTER TABLE ... ADD COLUMNS (col type, ...) for the missing ones (log each one)
    Your generator adds customers.city_id / neighborhood_id at batch 20 and
    orders.tax_rate / commission_rate at batch 60, so this WILL run one day.
    Question: what should happen if a column's TYPE changed? (dlt's contract freezes that upstream.)
    """
    raise NotImplementedError


def merge(spark: SparkSession, table: SourceTable, df: DataFrame) -> None:
    """Upsert the batch into the bronze table.

    TODO:
      - register df as a temp view
      - MERGE INTO <bronze> t USING <view> s ON t.<pk> = s.<pk>
          WHEN MATCHED AND s.<cursor> >= t.<cursor> THEN UPDATE SET *
          WHEN NOT MATCHED THEN INSERT *
    Why `>=`: replaying old landing files must never overwrite a newer version.
    Why `>=` and not `>`: a re-run of the same batch (crash before the log write) stays harmless.
    """
    raise NotImplementedError


def log_load(spark: SparkSession, table: SourceTable, load_ids: list[str], rows: int) -> None:
    """Record the processed load_ids for this table in LOG_TABLE. Called LAST, after the MERGE.

    Why last: if the job dies between MERGE and this write, the re-run merges the same batch again,
    which is harmless (see merge). The other order would silently lose a batch.
    """
    raise NotImplementedError


def process_table(spark: SparkSession, table: SourceTable, completed: list[str]) -> int:
    """Steps 1-8 for one table. Returns the number of rows merged (0 = nothing new).

    TODO:
      - new = completed load_ids not in processed_load_ids(...)   (keep the order)
      - nothing new -> log it and return 0
      - read -> dedupe -> add metadata -> ensure table -> add new columns -> merge -> log
      - log rows read vs rows after dedupe (the difference = duplicates removed)
    """
    raise NotImplementedError


def run(table_names: list[str] | None = None) -> dict[str, int]:
    """Process the selected tables. Returns rows merged per table.

    TODO:
      - get_tables(table_names) FIRST (a typo fails before Spark is touched)
      - spark = get_spark(); ensure_log_table(spark); completed = completed_load_ids(spark) (once)
      - process_table for each table
      - stop the session at the end, also when something failed (try/finally)
    Decision: if one table fails, stop everything, or continue with the others and fail at the end?
    """
    raise NotImplementedError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """TODO: --tables (one or more names, default: all), the same as the ingestion CLI."""
    raise NotImplementedError


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code: 0 ok, 1 failed.

    TODO:
      - logging: move configure_logging() from ingestion/pipeline.py into utils/logging.py
        and import it here and there (do not copy-paste it)
      - parse args, run(...) in try/except, log.exception on failure, return 1 / 0
    """
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
