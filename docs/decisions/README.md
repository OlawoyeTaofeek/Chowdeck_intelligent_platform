# Architecture Decision Records

Each file records one design decision: the problem, what we chose, what we rejected, and what it costs us.
A decision is never edited after the fact: if it changes, a new record supersedes the old one.

| # | Decision | Status |
|---|---|---|
| [001](001-landing-zone-before-iceberg.md) | Land raw Parquet in MinIO before Iceberg | Accepted |
| [002](002-incremental-append-extraction-with-dlt.md) | Incremental, append-only extraction with dlt | Accepted |
| [003](003-ingestion-log-for-incremental-bronze.md) | An ingestion log drives incremental bronze loads | Accepted |
| [004](004-monthly-partitions-for-fact-tables.md) | Monthly partitions for fact tables only | Accepted |
| [005](005-merge-on-read-for-fact-tables.md) | Merge-on-read for fact tables | Accepted |
| [006](006-time-columns-extracted-as-text.md) | Postgres TIME columns are extracted as text | Accepted |
| [007](007-simulated-source-changes-with-answer-key.md) | Simulated source changes, with an answer key | Accepted |

## Template

```markdown
# NNN. Title

- Status: Proposed | Accepted | Superseded by NNN
- Date: YYYY-MM-DD

## Context
The problem and the forces at play.

## Decision
What we do.

## Alternatives considered
What we rejected and why.

## Consequences
What gets easier, what gets harder, and what we must do because of it.
```
