# 002. Incremental, append-only extraction with dlt

- Status: Accepted
- Date: 2026-12-12

## Context

19 Postgres tables, some growing every night (orders, payments, deliveries). Re-extracting everything
each run does not scale. Rows are updated after insert (an order moves from placed to delivered), and
transactions can commit after rows with a later `updated_at` have already been read.

## Decision

- dlt `sql_table` with the pyarrow backend and `reflection_level="full_with_precision"`, so decimals
  and timestamps keep their exact types.
- Incremental on `updated_at`, `row_order="asc"`, with a lookback of 2 hours (`lag=7200`): each run
  re-reads the last 2 hours before the saved watermark, to catch late-committing transactions.
- `write_disposition="append"` to the filesystem destination: landing only ever grows.
- Schema contract: tables and columns evolve; `payments` freezes columns and data types.
- PII columns are tagged with an `x-pii` hint in `ingestion/tables.py`.
- A full refresh uses `refresh="drop_resources"`, which resets only the selected tables.

## Alternatives considered

- **`merge` write disposition in dlt.** Merging belongs in bronze, where Iceberg gives transactions;
  the landing zone should be a faithful log of what was delivered ([001](001-landing-zone-before-iceberg.md)).
- **No lookback.** Simpler, but silently misses rows from late commits.
- **`refresh="drop_sources"`.** Tested: it also wiped the landing files of tables that were not selected.

## Consequences

- The lookback deliberately delivers the same row in more than one load (order 2814 appeared once per
  load). Bronze must deduplicate: see [003](003-ingestion-log-for-incremental-bronze.md).
- Hard deletes in Postgres are not captured by an `updated_at` cursor. That needs CDC (planned).
- New source columns flow through automatically; bronze must add them to the Iceberg table.
- The 2-hour lag is a judgment call, not a measured value; revisit with real commit latencies.
