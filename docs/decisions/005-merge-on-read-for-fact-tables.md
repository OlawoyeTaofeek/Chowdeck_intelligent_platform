# 005. Merge-on-read for fact tables

- Status: Accepted
- Date: 2026-12-12

## Context

Every bronze run MERGEs changed rows into Iceberg ([003](003-ingestion-log-for-incremental-bronze.md)).
Orders change status over their lifetime, so each nightly run updates rows scattered across many data
files. Iceberg can write a row-level change in two ways:

- **Copy-on-write** (the default): rewrite every data file that contains a changed row.
  Expensive writes, fastest reads.
- **Merge-on-read**: write small delete files ("file X, row N is gone") plus the new rows.
  Cheap writes; readers apply the deletes on the fly.

## Decision

- All bronze tables use Iceberg `format-version = 2`, which supports row-level deletes.
- The four fact tables set `write.merge.mode`, `write.update.mode` and `write.delete.mode` to
  `merge-on-read`.
- Dimension tables keep the copy-on-write default.

## Alternatives considered

- **Copy-on-write everywhere.** Changing one order rewrites a whole file of thousands; a nightly run
  would rewrite most of the fact tables.
- **Merge-on-read everywhere.** Dimension tables are small and rarely change; a rewrite is cheap and
  keeps their reads simplest.
- **Format version 3** (deletion vectors). Newer and more efficient, but not all readers (Trino,
  DuckDB) support it fully yet. Can be upgraded later; never downgraded.

## Consequences

- Nightly MERGEs on facts write only what changed.
- Delete files accumulate and slowly make reads slower. Requires scheduled maintenance:
  `rewrite_data_files`, `rewrite_position_delete_files` and `expire_snapshots` (planned as an Airflow task).
- The benefit is not yet measured; the large-profile benchmark should compare both modes.
