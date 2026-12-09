"""HOW to ingest: extract the Chowdeck source tables from Postgres into the landing zone.

    Postgres app.<table>  --dlt-->  s3://landing/app/<table>/<load_id>.<file_id>.parquet

Design (the reasons are in README.md next to this file):
- append-only: landing keeps every version of every row; bronze deduplicates later
- incremental on `updated_at`, with a lookback (lag) to catch late-committing transactions
- Parquet, pyarrow backend, exact decimals (reflection_level="full_with_precision")
- one pipeline, one source, one resource per table -> one load_id per run

Run:
    python -m chowdeck_intelligent_platform.ingestion.pipeline                  # all tables
    python -m chowdeck_intelligent_platform.ingestion.pipeline --tables orders  # some tables
    python -m chowdeck_intelligent_platform.ingestion.pipeline --full-refresh   # reset state

Config and secrets are NOT in this file. dlt reads them from .dlt/config.toml,
.dlt/secrets.toml, or environment variables (e.g. SOURCES__SQL_DATABASE__CREDENTIALS).
"""

from __future__ import annotations

import argparse
import logging
import sys

import dlt
from dlt.sources.sql_database import sql_table
from dlt.common.pendulum import pendulum

from chowdeck_intelligent_platform.ingestion.tables import SOURCE_SCHEMA, SourceTable, get_tables

PIPELINE_NAME = "chowdeck_postgres_to_landing"  # the identity of the state: do not rename casually
DATASET_NAME = "app"  # the folder under the bucket: s3://landing/app/...
LAG_SECONDS = 2 * 60 * 60  # lookback window. TODO: decide, and write down why
INITIAL_VALUE = None  # TODO: the first cursor value (a timezone-aware datetime), or None for everything

log = logging.getLogger(__name__)


def build_resource(table: SourceTable):
    """One incremental, append-only dlt resource for one source table.

    TODO:
      1. sql_table(...) with:
           table, schema=SOURCE_SCHEMA, backend="pyarrow",
           reflection_level="full_with_precision", chunk_size=...,
           incremental=dlt.sources.incremental(<cursor>, initial_value=..., lag=...)
         No credentials argument: dlt finds them in secrets.toml.
      2. .apply_hints(primary_key=..., write_disposition="append")
      3. return the resource
    Question to answer for yourself: what does `lag` do to the number of rows per run?
    """
    raise NotImplementedError


@dlt.source(name="chowdeck_app")
def chowdeck_source(table_names: list[str] | None = None):
    """A dlt source with one resource per selected table.

    TODO: get_tables(table_names), then yield build_resource(t) for each one.
    """
    raise NotImplementedError


def run(table_names: list[str] | None = None, full_refresh: bool = False):
    """Run the extract once and return dlt's LoadInfo.

    TODO:
      1. pipeline = dlt.pipeline(pipeline_name=..., destination="filesystem", dataset_name=...)
      2. info = pipeline.run(chowdeck_source(table_names), loader_file_format="parquet",
                             refresh="drop_sources" if full_refresh else None)
      3. info.raise_on_failed_jobs()  -> never report success when a file failed to load
      4. log the row count per table
         (hint: pipeline.last_trace.last_normalize_info.row_counts)
      5. return info
    """
    raise NotImplementedError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """TODO: --tables (zero or more names, default: all) and --full-refresh (a flag)."""
    raise NotImplementedError


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code: 0 ok, 1 failed.

    TODO:
      - logging.basicConfig(level=logging.INFO, format=...)  (time, level, logger name, message)
      - args = parse_args(argv)
      - run(...) inside try/except: log the exception with log.exception(...) and return 1
      - return 0
    Airflow and `make ingest` decide success from this exit code.
    """
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
