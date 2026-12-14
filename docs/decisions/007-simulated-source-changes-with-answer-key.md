# 007. Simulated source changes, with an answer key

- Status: Accepted
- Date: 2026-12-14

## Context

The generator wrote each simulated week in one transaction and never touched those rows again. Each order
was written as it would look at the end of the whole simulation. So a week-N order refunded 30 hours later
was inserted already refunded, with an `updated_at` in the future, and a review written two days after
delivery was inserted in week N. An incremental pipeline run against that source only ever sees inserts.
It never proves that its update path (dlt lookback, bronze MERGE) works.

## Decision

- Each order's whole story is drawn once (`OrderStory`). A pure function (`_apply_cutoff`) gives the rows
  as the database shows them at any moment. Week N writes the rows as of the end of week N.
- Every later week in which a row looks different gets a planned change, stored in `sim.changes`
  (migration 014). It is applied in that week's transaction as an upsert that keeps its real
  `updated_at` (`app.preserve_updated_at`).
- `sim.changes` is also the answer key. `make audit` compares Postgres, the answer key and bronze.
- Four pipeline problems are injected, the common ones (rates in `PipelineProblems`):
  - **Late-arriving data:** an order synced 1-2 weeks late. Event times stay in the old week,
    `updated_at` is the sync time. Bronze writes into an old month partition; gold needs a lookback.
  - **Duplicated events:** a double-tapped order, a twin seconds later with a new id. Silver flags it.
  - **Schema evolution:** an app release adds `orders.rider_tip` (ALTER TABLE in that week). dlt
    and bronze must pick the column up.
  - **Backfill:** finance re-rates the commission of a past window of orders in one UPDATE. Bronze
    merges into old partitions; gold rebuilds the affected months.
- Orders also complete, get refunded and get reviewed in later weeks. That is how orders work, so it
  is not a dial.
- Out of scope, to keep the project focused: problems only CDC can catch (hard deletes, commits
  older than the 2-hour lookback) and edge cases like same-timestamp rewrites. Migration 014's trigger
  still allows a loader to keep an unchanged `updated_at`, which is harmless.
- Decisions about which rows are affected hash (seed, problem, key), so a re-run or resume changes the
  same rows. `make simulate-weekly` runs generate, ingest and bronze one week at a time, like production.

## Alternatives considered

- **Mutate rows with random UPDATEs.** Not reproducible, and the changes could contradict each other (a
  refund before delivery).
- **Re-generate earlier weeks to find what changes.** Earlier weeks are not in memory on resume, and
  rider selection depends on market state.
- **Keep the planned changes in the state file.** Not atomic with the week's transaction: a crash between the
  two would lose or duplicate changes.

## Consequences

- The source behaves like a real OLTP database: about 2-3% of a week's rows change in a later week.
- The pipeline can be tested in two modes. In bulk mode (one extract) only final versions are seen. In
  weekly mode, in-flight versions are extracted and later overwritten.
- `make ingest FULL_REFRESH=1` exported `FULL_REFRESH` to dlt, which reads it as its deprecated alias for
  `dev_mode` (a new timestamped landing dataset per run). The makefile now `unexport`s it.
- SCD2 built from bronze would only see the last version per extract. History comes from the landing zone.
