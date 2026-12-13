# 006. Postgres TIME columns are extracted as text

- Status: Accepted
- Date: 2026-12-14

## Context

`restaurants.opens_at` and `closes_at` are Postgres `TIME` columns. dlt wrote them to landing as
Parquet TIME, and Spark 4.1 could not read the restaurants files at all:
`[UNSUPPORTED_TIME_TYPE] The data type TIME is not supported`. Iceberg's Spark integration cannot
write a time column either, so the table could never reach bronze.

## Decision

The extract turns every TIME column into text, using two dlt hooks in `ingestion/pipeline.py`:

- `table_adapter_callback` declares the column as text in dlt's schema (dlt takes types from here);
- `query_adapter_callback` selects it as `column::text`, so Postgres sends `'08:00:00'` (dlt takes
  values from here).

The first hook alone worked, but dlt then converted the time values itself: a warning on every run
and values like `08:00:00.000000`. Silver parses the text back into a time-of-day.

## Alternatives considered

- **Enable Spark's experimental TIME type and cast in bronze.** Still cannot be written to Iceberg
  through Spark, and the flag is not stable yet.
- **Store minutes since midnight as an integer.** Compact, but unreadable in landing and bronze.
- **Change the Postgres column type.** The source belongs to the app, not to the pipeline.

## Consequences

- Every reader of landing (Spark, DuckDB, Trino) can read every table.
- It applies to any TIME column in any table automatically; no per-table configuration.
- Bronze holds the time as a string; silver must parse it.
- Switching the type needed a full refresh of `restaurants` (`--full-refresh`), because dlt's
  schema contract freezes data types.
