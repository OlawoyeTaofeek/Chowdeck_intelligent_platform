# 004. Monthly partitions for fact tables only

- Status: Accepted
- Date: 2026-12-12

## Context

Fact tables (orders, order_items, payments, deliveries) grow without limit and are almost always
queried by time range. Dimension tables (countries, cities, restaurants, customers...) are small.
Partitioning speeds up time filters, but every partition holds at least one file, so too many
partitions creates the small-files problem.

## Decision

- Partition the four fact tables by `months(created_at)` using Iceberg hidden partitioning.
- Leave reviews and all dimension tables unpartitioned.

## Why `created_at` and why months

- `created_at` never changes, so a row never moves partition when it is updated. `updated_at` would
  move rows around on every status change.
- Updates hit recent orders, so writes concentrate in the latest partitions.
- At the current volume (a few thousand orders a week), daily partitions would hold tiny files.
  Monthly partitions keep files reasonably sized.
- Hidden partitioning: queries filter on `created_at` and Iceberg prunes months automatically. No
  `created_month` column for users to know about.

## Alternatives considered

- **`days(created_at)`.** Finer pruning, far too many small files at this volume.
- **Partition everything.** Small tables would become many tiny files for no gain.
- **No partitioning.** Fine today, but every time filter would scan the whole history as it grows.

## Consequences

- Time-filtered queries on facts read only the relevant months.
- Iceberg partition evolution allows switching to days later without rewriting old data.
- Queries that filter on other columns (e.g. `restaurant_id`) get no partition pruning; they rely on
  file-level min/max statistics.
