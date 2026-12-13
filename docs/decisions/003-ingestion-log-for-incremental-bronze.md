# 003. An ingestion log drives incremental bronze loads

- Status: Accepted
- Date: 2026-12-12

## Context

Landing grows with every dlt run ([002](002-incremental-append-extraction-with-dlt.md)). Bronze must
process each load exactly once in effect, survive crashes at any point, and never read a load that dlt
is still writing. The same row can arrive in several loads.

## Decision

Bronze keeps its own bookkeeping table, `lakehouse.bronze._ingestion_log`
(`table_name`, `load_id`, `row_count`, `finished_at`), and for each table:

1. **New loads** = completed loads (dlt's `_dlt_loads`, status 0, written only after a load finishes)
   minus loads already in the log for this table.
2. **Read** only those loads' files with one brace glob, with `mergeSchema` so new columns survive.
3. **Dedupe**: one row per primary key; highest cursor wins, ties go to the latest load.
4. **Add metadata**: `_source_load_id` (lineage) and `_ingested_at` (freshness); drop dlt columns.
5. **Create** the table empty if missing, **add** new columns, then **MERGE**:
   update when `source.cursor >= target.cursor`, insert when not matched.
6. **Log last**, one row per load, including loads with 0 rows for this table.

## Alternatives considered

- **Track a timestamp watermark in bronze.** Timestamps are ambiguous at the boundary; load ids are exact.
- **List the landing folder and remember file names.** Can pick up files of a load still in progress.
- **Overwrite bronze from all of landing every run.** Simple and correct, but cost grows with history.
- **One log row per run instead of per load and table.** A failure in one table would block or
  mislabel the others.

## Consequences

- Idempotent: a crash after the MERGE but before the log replays the same loads, and the dedupe plus
  the cursor guard give the same result.
- Incremental: each run reads only new files.
- Out-of-order loads cannot overwrite newer data, because of the cursor guard.
- Tables progress independently; a failed table is retried on the next run.
- After a dlt full refresh, bronze must be rebuilt, since the old load ids no longer describe landing.
