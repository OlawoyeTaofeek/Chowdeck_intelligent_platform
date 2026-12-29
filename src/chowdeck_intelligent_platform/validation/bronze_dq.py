"""Bronze data quality with Great Expectations: measure and record, never block.

Runs after `make bronze`. For every bronze table it validates one GX suite and appends
one row per expectation to lakehouse.bronze._dq_results.

    PASS   the expectation held
    WARN   it did not (bronze keeps the rows; silver deals with them)
    ERROR  the check itself broke (wrong column, bad SQL): exit code 1

Run:  make dq-bronze            (TABLES="orders payments" for a subset)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from datetime import datetime
from pathlib import Path

import great_expectations as gx
from great_expectations.core import ExpectationSuiteValidationResult
from pyspark.sql import DataFrame, SparkSession

from chowdeck_intelligent_platform.ingestion.tables import SourceTable, get_tables
from chowdeck_intelligent_platform.lakehouse.bronze import CATALOG, NAMESPACE, bronze_table, get_spark
from chowdeck_intelligent_platform.utils.logging import configure_logging

log = logging.getLogger("chowdeck_intelligent_platform.validation.bronze_dq")

TABLES = {t.name: t for t in get_tables()}
RESULTS_TABLE = f"{CATALOG}.{NAMESPACE}._dq_results"
CONTRACT_FILE = Path(__file__).resolve().parents[3] / "contracts" / "bronze_columns.json"
FRESHNESS_DAYS = 8  # one weekly batch plus a day of slack


# ---------------------------------------------------------------------------
# Inputs: the column contract and the simulated clock
# ---------------------------------------------------------------------------


def write_contract(spark: SparkSession) -> None:
    """Snapshot today's bronze columns into CONTRACT_FILE (run once, then edit by hand)."""
    # TODO: {name: spark.table(bronze_table(t)).columns for name, t in TABLES.items()}
    #       drop "rider_tip" from orders so the schema check has something to find,
    #       then json.dump(..., indent=2) to CONTRACT_FILE (mkdir parents first).
    raise NotImplementedError


def load_contract() -> dict[str, list[str]]:
    """Expected columns per table, from CONTRACT_FILE."""
    # TODO: json.loads(CONTRACT_FILE.read_text())
    raise NotImplementedError


def sim_now(spark: SparkSession) -> datetime:
    """The simulation's 'now' (not the wall clock), for the freshness check."""
    # TODO: max(updated_at) across the transaction tables, or max(window_end) from
    #       Postgres sim.batches. Pick one and say why in the docstring.
    raise NotImplementedError


# ---------------------------------------------------------------------------
# Suites
# ---------------------------------------------------------------------------


def generic_expectations(table: SourceTable, columns: list[str], now: datetime) -> list:
    """Checks every table gets: key not null + unique, not empty, contract, freshness."""
    pk = table.primary_key
    return [
        gx.expectations.ExpectColumnValuesToNotBeNull(column=pk),
        # TODO: unique pk
        # TODO: row count >= 1
        # TODO: ExpectTableColumnsToMatchSet(column_set=columns, exact_match=True)
        # TODO: ExpectColumnMaxToBeBetween(column="updated_at", min_value=now - FRESHNESS_DAYS)
        #       (only if "updated_at" is in columns)
    ]


def orders_expectations() -> list:
    """Order rules: known status, timestamps in order, amounts >= 0, double-tap twins."""
    return [
        # TODO: ExpectColumnValuesToBeInSet(column="order_status", value_set=[...from the DDL...])
        # TODO: ExpectColumnPairValuesAToBeGreaterThanB(column_A="updated_at",
        #       column_B="created_at", or_equal=True)
        # TODO: ExpectColumnValuesToBeBetween(column="total_amount", min_value=0)
        # TODO: UnexpectedRowsExpectation(description="double-tap twins",
        #       unexpected_rows_query="SELECT ... FROM {batch} a JOIN {batch} b ...")
    ]


# Table-specific extras; tables not listed get only the generic checks.
EXTRA_EXPECTATIONS = {
    "orders": orders_expectations,
    # TODO: "payments", "deliveries", "order_items", "reviews": order_id not null, ...
}


def build_suite(table: SourceTable, columns: list[str], now: datetime) -> gx.ExpectationSuite:
    """Generic checks plus the table's extras, in one suite."""
    suite = gx.ExpectationSuite(name=f"bronze_{table.name}")
    # TODO: add every expectation from generic_expectations(...) and
    #       EXTRA_EXPECTATIONS.get(table.name, list)() with suite.add_expectation(e)
    return suite


# ---------------------------------------------------------------------------
# Validate and record
# ---------------------------------------------------------------------------


def validate(datasource, table: SourceTable, df: DataFrame, suite: gx.ExpectationSuite
             ) -> ExpectationSuiteValidationResult:
    """Run the whole suite in one pass over the DataFrame."""
    # TODO: datasource.add_dataframe_asset(name=table.name)
    #         .add_batch_definition_whole_dataframe("all")
    #         .get_batch(batch_parameters={"dataframe": df})
    #       return batch.validate(suite)
    raise NotImplementedError


def to_rows(table: SourceTable, result: ExpectationSuiteValidationResult, run_id: str,
            run_at: datetime) -> list[dict]:
    """One flat dict per expectation, status PASS / WARN / ERROR."""
    rows = []
    for r in result.results:
        # TODO: read r.expectation_config.type, r.expectation_config.kwargs.get("column"),
        #       r.success, r.result.get("unexpected_count"), r.result.get("observed_value"),
        #       and whether the check crashed (see check_crashed() in notebooks/002_data_quality.ipynb):
        #       GX does NOT raise on a missing column, and raised_exception can sit at the top of
        #       r.exception_info OR one level down under a metric id. Crashed -> ERROR, not WARN.
        #       Store observed_value as a string (it can be a list, a number or a date).
        pass
    return rows


def ensure_results_table(spark: SparkSession) -> None:
    """Create lakehouse.bronze._dq_results if it does not exist (like ensure_log_table)."""
    # TODO: CREATE TABLE IF NOT EXISTS {RESULTS_TABLE} (run_id STRING, run_at TIMESTAMP,
    #       table_name STRING, expectation STRING, column_name STRING, status STRING,
    #       unexpected_count BIGINT, observed_value STRING) USING iceberg
    raise NotImplementedError


def save_results(spark: SparkSession, rows: list[dict]) -> None:
    """Append this run's rows to the results table."""
    # TODO: spark.createDataFrame(rows, schema=...).writeTo(RESULTS_TABLE).append()
    raise NotImplementedError


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run(table_names: list[str] | None = None) -> list[dict]:
    """Validate the chosen bronze tables and save the results; returns the rows."""
    spark = get_spark()
    ensure_results_table(spark)
    contract = load_contract()
    now = sim_now(spark)

    context = gx.get_context(mode="ephemeral")
    datasource = context.data_sources.add_spark(name="bronze")
    run_id, run_at = uuid.uuid4().hex, datetime.now()

    rows: list[dict] = []
    for name in table_names or list(TABLES):
        table = TABLES[name]
        df = spark.table(bronze_table(table))
        suite = build_suite(table, contract[name], now)
        rows += to_rows(table, validate(datasource, table, df, suite), run_id, run_at)

    save_results(spark, rows)
    return rows


def print_summary(rows: list[dict]) -> None:
    """One line per non-PASS row, then the totals."""
    # TODO: print table, expectation, column, status, unexpected_count / observed_value
    raise NotImplementedError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tables", nargs="+", choices=sorted(TABLES), help="default: all")
    parser.add_argument("--write-contract", action="store_true",
                        help="snapshot bronze columns into the contract file and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = parse_args(argv)
    if args.write_contract:
        write_contract(get_spark())
        return 0
    rows = run(args.tables)
    print_summary(rows)
    return 1 if any(r["status"] == "ERROR" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
