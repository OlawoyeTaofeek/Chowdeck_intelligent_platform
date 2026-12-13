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
    python -m chowdeck_intelligent_platform.ingestion.pipeline --tables orders --full-refresh
        # source was rebuilt: delete these tables' landing files + watermarks, reload fully

Config and secrets are NOT in this file. dlt reads them from .dlt/config.toml,
.dlt/secrets.toml, or environment variables (e.g. SOURCES__SQL_DATABASE__CREDENTIALS).
"""

from __future__ import annotations

import argparse
import logging
import sys

import dlt
import sqlalchemy as sa
from dlt.common.pipeline import LoadInfo
from dlt.sources.sql_database import sql_table

from chowdeck_intelligent_platform.ingestion.tables import SOURCE_SCHEMA, SourceTable, get_tables
from chowdeck_intelligent_platform.utils.logging import configure_logging

PIPELINE_NAME = "chowdeck_postgres_to_landing"  # the identity of the state: do not rename casually
DATASET_NAME = "app"  # the folder under the bucket: s3://landing/app/...
LAG_SECONDS = 2 * 60 * 60  # lookback window, see docs/decisions/002
INITIAL_VALUE = None  # TODO: the first cursor value (a timezone-aware datetime), or None for everything

# A fixed name, not __name__: under `python -m` __name__ is "__main__", which is outside our
# package logger, so the messages would miss configure_logging()'s handler.
log = logging.getLogger("chowdeck_intelligent_platform.ingestion.pipeline")


# TIME columns are extracted as text ('08:00:00'), see docs/decisions/006: Spark cannot read
# Parquet TIME (UNSUPPORTED_TIME_TYPE) and Iceberg's Spark integration cannot write it.
# Two hooks, because dlt takes the column TYPE from the reflected table and the VALUES from the query.
class _TimeAsText(sa.Text):
    """Marks a column that was TIME in Postgres (so the query hook can find it)."""

    cache_ok = True


def _time_as_text(table: sa.Table) -> sa.Table:
    """table_adapter_callback: declare every TIME column as text in dlt's schema."""
    for column in table.columns:
        if isinstance(column.type, sa.Time):
            column.type = _TimeAsText()
    return table


def _cast_time_columns(query, table: sa.Table):
    """query_adapter_callback: SELECT those columns as ::text, so Postgres sends '08:00:00'."""
    columns = [
        sa.cast(c, sa.Text()).label(c.name) if isinstance(c.type, _TimeAsText) else c
        for c in query.selected_columns
    ]
    return query.with_only_columns(*columns)


def build_resource(table: SourceTable):
    """One incremental, append-only dlt resource for one source table.

    One incremental, append-only dlt resource for one source table.

    Reads rows whose cursor is newer than the saved watermark minus LAG_SECONDS. The lag
    re-reads a window each run, so some rows land twice; that is intended and bronze
    deduplicates them with MERGE. Per-table settings (PII labels, a stricter schema
    contract) come from the SourceTable card.
    """
    table_resource = sql_table(
        table=table.name,
        schema=SOURCE_SCHEMA,
        backend='pyarrow',
        chunk_size=50_000, 
        reflection_level="full_with_precision",
        table_adapter_callback=_time_as_text,
        query_adapter_callback=_cast_time_columns,
        incremental=dlt.sources.incremental(
            cursor_path=table.cursor,
            initial_value=INITIAL_VALUE,
            lag=LAG_SECONDS,
            primary_key=table.primary_key,
            row_order="asc"
        )
    )

    table_resource.apply_hints(
        primary_key=table.primary_key,
        write_disposition="append",
        # the cursor must never be null (a null row could never be picked up), plus the card's hints
        columns={table.cursor: {"nullable": False}, **table.column_hints},
    )

    if table.schema_contract is not None:
        table_resource.apply_hints(schema_contract=table.schema_contract)

    return table_resource


@dlt.source(
    name="chowdeck_app",
    section="sql_database",
    schema_contract={"tables": "evolve", "columns": "evolve", "data_type": "freeze"},
)
def chowdeck_source(table_names: list[str] | None = None):
    """A dlt source with one resource per selected table."""

    tables = get_tables(table_names)
    for table in tables:
        yield build_resource(table)


def run(table_names: list[str] | None = None, full_refresh: bool = False) -> LoadInfo:
    """Run the extract once and return dlt's LoadInfo.

    full_refresh=True is for when the source was rebuilt (e.g. `make generate-fresh`): for the
    selected tables only, it deletes their landing files and watermarks, then reloads everything.
    It uses refresh="drop_resources" on purpose: "drop_sources" would also wipe the landing
    files of every table NOT selected. Bronze must be rebuilt after a full refresh.
    """
    get_tables(table_names)  # fail fast on a typo, before the pipeline or any connection is set up

    pipeline = dlt.pipeline(
        pipeline_name=PIPELINE_NAME,
        destination="filesystem",
        dataset_name=DATASET_NAME,
    )
    log.info(
        "Extracting %s to %s/%s%s",
        ", ".join(table_names) if table_names else "all tables",
        pipeline.destination.destination_name,
        DATASET_NAME,
        " (FULL REFRESH)" if full_refresh else "",
    )

    info = pipeline.run(
        chowdeck_source(table_names),
        loader_file_format="parquet",
        refresh="drop_resources" if full_refresh else None,
    )
    info.raise_on_failed_jobs()  # never report success when a file failed to load

    row_counts = pipeline.last_trace.last_normalize_info.row_counts
    for table, rows in sorted(row_counts.items()):
        if not table.startswith("_dlt"):  # skip dlt's own bookkeeping tables
            log.info("  %-32s %8d rows", table, rows)
    log.info("Load %s finished", ", ".join(info.loads_ids) or "(nothing new)")
    return info


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m chowdeck_intelligent_platform.ingestion.pipeline",
        description="Extract the Chowdeck source tables from Postgres into s3://landing (dlt).",
    )
    parser.add_argument(
        "--tables",
        nargs="+",
        metavar="TABLE",
        help="only these tables (default: all tables in tables.py)",
    )
    parser.add_argument(
        "--full-refresh",
        action="store_true",
        help="delete the selected tables' landing files and watermarks, then reload them fully",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code: 0 ok, 1 failed.

    Airflow and `make ingest` decide success from this exit code.
    """
    configure_logging()
    args = parse_args(argv)
    try:
        run(table_names=args.tables, full_refresh=args.full_refresh)
    except Exception:
        log.exception("Ingestion failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
