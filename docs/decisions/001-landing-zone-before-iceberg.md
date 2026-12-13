# 001. Land raw Parquet in MinIO before Iceberg

- Status: Accepted
- Date: 2026-12-12

## Context

Data leaves the Postgres app database and must end up in Iceberg tables (bronze, silver, gold).
The extract tool (dlt) and the lakehouse engine (Spark + Iceberg) fail in different ways and change at
different speeds. If the extract writes straight into Iceberg, a bug in the merge logic means going
back to Postgres to re-extract, and the source may have changed since.

## Decision

dlt writes raw, append-only Parquet files to a landing zone in MinIO:
`s3://landing/app/<table>/<load_id>.<file_id>.parquet`. Every row carries `_dlt_load_id`.
A separate Spark job (bronze) reads the landing files and merges them into Iceberg.

## Alternatives considered

- **dlt straight to Iceberg.** Fewer moving parts, but extract and table maintenance become one step:
  a merge bug corrupts the table and there is no raw copy to rebuild from.
- **Spark reads Postgres over JDBC.** Puts load on the app database at Spark's pace and loses dlt's
  incremental state, schema contracts and PII hints.

## Consequences

- Bronze can be rebuilt at any time from landing, without touching Postgres.
- Landing is the audit trail: what the source looked like at each load.
- Extract and transform can be swapped independently (Airbyte can write to `s3://landing/airbyte/`
  later for comparison).
- Storage is used twice, and landing needs a retention policy eventually.
- Two jobs must agree on which loads are done: see [003](003-ingestion-log-for-incremental-bronze.md).
