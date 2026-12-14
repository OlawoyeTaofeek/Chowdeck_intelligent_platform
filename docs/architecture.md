# Architecture

How the Chowdeck Intelligence Platform is put together, why each piece is there, and why it was
chosen over the obvious alternatives. For a guided tour of every container and command, see
[what-we-have-built.md](what-we-have-built.md); for KPIs, the gold star schema and ML datasets,
see [data-model.md](data-model.md); for individual decisions, see the
[decision records](decisions/README.md).

> Status date: 2026-12-14. **Built** = running and verified. **Planned** = designed, not built yet.
> All data is synthetic (see the README).

---

## 1. The problem

A food-delivery business (modelled on Chowdeck and Glovo) runs on an operational Postgres
database: customers order from restaurants in six African markets, riders deliver, people pay and
review. The data platform must turn that into:

- trustworthy analytics (growth, retention, unit economics per city);
- features and predictions for machine learning (delivery time, churn);
- a governed interface that AI agents can query safely.

Without slowing down the app database, losing history, or leaking personal data.

---

## 2. The design at a glance

```mermaid
flowchart LR
    subgraph Source
        GEN[Synthetic generator<br/>weekly batches] --> PG[(Postgres 17<br/>app schema, 19 tables)]
    end
    subgraph Ingestion
        PG -->|dlt, incremental<br/>on updated_at| LAND[(MinIO<br/>s3://landing<br/>raw Parquet, append-only)]
    end
    subgraph Lakehouse["Lakehouse (Apache Iceberg on MinIO, Polaris REST catalog)"]
        LAND -->|Spark: dedupe + MERGE| BR[bronze<br/>1 row per key]
        BR -.->|Spark, planned| SV[silver<br/>clean, typed, PII masked]
        SV -.->|dbt, planned| GD[gold<br/>facts, dims, SCD2]
    end
    subgraph Serving
        GD -.-> TR[Trino]
        BR --> TR
        TR --> MB[Metabase]
        BR --> DK[DuckDB<br/>ad-hoc]
        GD -.-> MCP[MCP server<br/>for AI agents]
    end
```

| Layer | Technology | Status |
|---|---|---|
| Source | Postgres 17, 13 versioned SQL migrations, constraints and triggers | Built |
| Synthetic data | Deterministic Python generator, 5 volume profiles, 6 markets | Built |
| Ingestion | dlt → Parquet in MinIO (`s3://landing`) | Built |
| Table format and catalog | Apache Iceberg v2, Apache Polaris (REST catalog) | Built |
| Processing | Spark 4.1 (standalone cluster + Spark Connect) | Built (bronze) |
| Bronze | Incremental, idempotent MERGE from landing, 19 tables | Built and verified |
| Silver | Cleaning, typing, PII masking, quarantine, SCD2 by hand | Planned |
| Gold | dbt on Trino: star schema, growth model, SCD2 snapshots | Planned |
| Query and BI | Trino, Metabase, DuckDB | Built |
| Lineage and metadata | OpenLineage → Marquez, OpenMetadata | Running, not yet wired end to end |
| Data quality | Great Expectations on bronze and silver | Planned |
| Orchestration | `make` targets with exit codes today; Airflow DAGs | Partly built |
| ML and AI | Features as Iceberg tables; RAG, MCP server, agents | Planned |

---

## 3. Principles

1. **Raw first, then refine.** Data is landed exactly as delivered, before any logic runs. Every
   later layer can be rebuilt from it.
2. **Every step is idempotent.** Running a job twice gives the same result as running it once.
   Crashes are fixed by re-running, never by hand.
3. **Open formats, no lock-in.** Parquet files and Iceberg tables behind a REST catalog: Spark,
   Trino, DuckDB and (later) Snowflake read the same tables.
4. **Decisions are written down.** Every non-obvious choice has a decision record with the
   alternatives that were rejected.
5. **Verify, don't assume.** Each layer is reconciled against its source (row counts, unique keys)
   before the next one is built.

---

## 4. Source: Postgres and the generator

**What:** 19 tables in an `app` schema: orders, order items, payments, deliveries, reviews,
customers and addresses, restaurants and menus, riders, and reference data (countries, cities,
neighborhoods, delivery zones, market launches, tax, fee, commission and service-charge configs).
The schema is built by 13 ordered migrations with foreign keys, CHECK constraints, indexes and
`updated_at` triggers.

**The generator** produces a realistic business, not random rows:

- Six markets (Nigeria, Ghana, Kenya, South Africa, Rwanda, Uganda), each with its own currency,
  tax, fees and launch date; cities launch over time and grow along a curve.
- Real restaurant brands as neighborhood branches ("Chicken Republic Yaba", "Java House
  Westlands"), mixed with fictional local kitchens.
- Culturally coherent names: first name and surname come from the same ethnic group (Yoruba,
  Igbo, Hausa, Akan, Kikuyu, Zulu, ...), weighted per city.
- Weekly batches, so the source grows like a real app (`make generate-next` = one more week).
- Deliberate pipeline problems: duplicates, late and out-of-order events, a backfill, and new
  columns appearing mid-run (schema evolution).
- Deterministic: the same profile and seed always produce the same data.

| Profile | Customers | Orders | Markets | Weeks |
|---|---|---|---|---|
| small | 1,000 | 20,000 | 2 | 12 |
| dev | 10,000 | 500,000 | 4 | 52 |
| **large** | **500,000** | **3,000,000** | **6** | **52** |
| full / stress | 2M / 10M | 20M / 50M | 6 | 104 / 156 |

**Why a generator instead of a public dataset:** a public dataset is static. This one grows every
week, has the quirks real pipelines must survive, and can be scaled from a laptop test to tens of
millions of rows.

---

## 5. Ingestion: dlt into a landing zone

**What:** dlt reads each Postgres table incrementally on `updated_at` and appends Parquet files to
`s3://landing/app/<table>/<load_id>.<file_id>.parquet`. Every row carries `_dlt_load_id`, and dlt
writes a completion record to `_dlt_loads` only after all of a load's files are written.

| Choice | Why | Instead of |
|---|---|---|
| Land raw files first | Bronze can be rebuilt without touching Postgres; landing is the audit trail | Writing straight into Iceberg: a merge bug would corrupt the table with no raw copy ([ADR 001](decisions/001-landing-zone-before-iceberg.md)) |
| Incremental on `updated_at` with a 2-hour lookback | Picks up inserts and updates; the lookback catches transactions that commit late | Full reloads (do not scale); no lookback (silently misses rows) |
| Append-only, merge later | Landing stays a faithful log; merging happens where Iceberg gives transactions | dlt `merge` mode ([ADR 002](decisions/002-incremental-append-extraction-with-dlt.md)) |
| pyarrow backend, exact precision | Decimals and timestamps keep their exact types | Default reflection (money as floats) |
| Schema contracts | New columns flow through; `payments` freezes columns and types | Silent schema drift |
| PII tagged at the source (`x-pii` hints) | Every later layer knows which columns are personal data | Discovering PII after the fact |
| TIME columns extracted as text | Spark and Iceberg cannot handle Postgres TIME ([ADR 006](decisions/006-time-columns-extracted-as-text.md)) | Experimental engine flags |

**Known gap:** hard deletes are not visible to an `updated_at` cursor. That needs CDC (Debezium),
which is planned.

---

## 6. Lakehouse: Iceberg on MinIO with Polaris

**What:** MinIO provides S3-compatible object storage. Tables use the Apache Iceberg format, and
Apache Polaris (an Iceberg REST catalog) records which tables exist and which snapshot of each
is current.

| Choice | Why | Instead of |
|---|---|---|
| Iceberg | ACID transactions, MERGE, schema and partition evolution, time travel, hidden partitioning; read by Spark, Trino, DuckDB and Snowflake | Plain Parquet folders: no transactions, no safe updates |
| REST catalog (Polaris) | Engine-neutral: every engine sees the same tables through one API; the same catalog type Snowflake Open Catalog uses | Hive Metastore (heavy, Hadoop-era); a catalog per engine |
| MinIO | Same S3 API as AWS, so moving to S3 changes configuration, not code | Local disk (not how production works) |

**Medallion layers:**

| Layer | Contents | Rule |
|---|---|---|
| bronze | The source as tables: one row per key, latest version, plus lineage columns | No renaming, no cleaning, no business logic. PII still raw (restricted). |
| silver (planned) | Clean, typed, standardised, PII hashed, bad rows quarantined | Row-level rules only, no aggregation |
| gold (planned) | Facts, dimensions, metrics for BI and ML | Business logic lives here, in dbt |

---

## 7. Bronze: incremental, idempotent MERGE

`lakehouse/bronze.py` runs per table:

```
1. find new loads    completed (dlt _dlt_loads) minus already processed (bronze._ingestion_log)
2. read              only those loads' files, with one brace glob; mergeSchema keeps new columns
3. dedupe            one row per primary key: highest updated_at, ties to the latest load
4. add metadata      _source_load_id (lineage), _ingested_at (freshness); drop dlt columns
5. create if missing empty Iceberg table, monthly partitions for facts
6. evolve schema     ALTER TABLE ADD COLUMNS for new columns; fail on type changes
7. merge             MERGE INTO ... WHEN MATCHED AND s.updated_at >= t.updated_at
8. log               one row per (table, load), written LAST
```

**Why this design** ([ADR 003](decisions/003-ingestion-log-for-incremental-bronze.md)):

- **Exactly-once in effect.** Load ids are exact, unlike timestamps. A crash after the MERGE but
  before the log replays the same loads, and the dedupe plus the `updated_at` guard give the same
  result.
- **Time only moves forward.** The guard means a replayed or out-of-order load can never overwrite
  a newer version with an older one.
- **Never reads half-written data.** Only loads listed in `_dlt_loads` are read.
- **Tables fail independently.** One failing table does not block the others; it is retried next
  run, and the job still exits non-zero so the orchestrator sees it.
- **Schema evolution without surprises.** New columns are added automatically (metadata-only in
  Iceberg); a changed type is a contract break, so the job stops instead of casting silently.
- **Rebuildable.** `make bronze REBUILD=1` drops the bronze tables and reloads them from landing.

**Physical design:**

- Fact tables (orders, order_items, payments, deliveries) are partitioned by `months(created_at)`:
  `created_at` never changes, so rows never move partition; months avoid tiny files at this
  volume ([ADR 004](decisions/004-monthly-partitions-for-fact-tables.md)).
- Fact tables use **merge-on-read**: a nightly MERGE writes small delete files instead of
  rewriting whole data files. Dimensions keep copy-on-write. Compaction is planned as a scheduled
  job ([ADR 005](decisions/005-merge-on-read-for-fact-tables.md)).

**Verified (2026-12-14):** all 19 tables match Postgres row for row with zero duplicate keys; a
second run reads nothing; the MERGE guard was tested with stale, newer and column-missing batches.

---

## 8. Serving: Trino, Metabase, DuckDB

- **Trino** queries Iceberg (through Polaris) and Postgres live, with one SQL dialect. It is the
  serving layer for BI and, later, for dbt and the AI agents.
- **Metabase** connects to Trino for dashboards.
- **DuckDB** reads the same Iceberg tables and landing files from a laptop, for quick checks.

Why Trino rather than querying through Spark: Spark is built for heavy batch work; Trino is built
for many concurrent, interactive queries, which is what dashboards and agents generate.

---

## 9. Planned layers

| Layer | Design |
|---|---|
| **Silver (Spark)** | Type and parse (TIME text → time), standardise emails, phones and codes, hash PII, quarantine bad rows with a reason, handle late-arriving facts, incremental from bronze. A hand-written SCD Type 2 for `menu_items` prices. |
| **Gold (dbt on Trino)** | Star schema: `fct_orders` (with `customer_order_number`, `days_since_previous_order`), `fct_order_items`, `fct_customer_monthly` (new / retained / resurrected / churned), `fct_daily_market`; SCD2 dimensions via dbt snapshots; point-in-time joins to the tax, fee and commission configs. |
| **Data quality** | Great Expectations: bronze warns (keys, nulls, freshness, reconciliation); silver blocks and quarantines (value sets, ranges, foreign keys, PII format). |
| **Orchestration** | Airflow: generate → ingest → bronze → checks → silver → dbt, with retries and backfills; Iceberg compaction and snapshot expiry as maintenance DAGs. |
| **Cloud** | Snowflake reading the same Iceberg tables through a catalog before dbt; AWS S3 in place of MinIO. |
| **Streaming** | Debezium CDC from Postgres through Kafka, to capture hard deletes and cut latency. |
| **ML** | Delivery-time and churn models; features and predictions stored as Iceberg tables. |
| **AI** | RAG over the decision records and docs, an MCP server exposing read-only tools (query gold, search docs, lineage, pipeline status, predictions), and agents on top. PII stays masked. |

---

## 10. Cross-cutting concerns

Organised by the undercurrents of *Fundamentals of Data Engineering* (Reis and Housley).

| Undercurrent | In place | Planned |
|---|---|---|
| **Security** | PII tagged at source; a dedicated MinIO user for pipelines (not the root account); secrets in env files, never in git | PII hashing in silver; read-only roles for Trino, Metabase and the MCP server |
| **Data management** | Decision records; Iceberg catalog; ingestion log as lineage; schema contracts | Great Expectations; SCD2; OpenLineage to Marquez end to end; OpenMetadata catalog |
| **DataOps** | Idempotent jobs; reconciliation checks; ruff and pytest; `make` targets with exit codes | CI; data-quality gates in the pipeline; alerting; Iceberg maintenance jobs |
| **Data architecture** | Landing + medallion lakehouse; open formats; reversible choices (partition evolution, rebuild from landing) | Silver, gold, Snowflake |
| **Orchestration** | Ordered `make` targets | Airflow DAGs with retries and backfills |
| **Software engineering** | Typed Python modules, CLIs, deterministic generator, tests | Tests for the lakehouse jobs; CI |

---

## 11. Trade-offs we accept

- **Data is stored twice** (landing and Iceberg). That is the price of being able to rebuild.
- **Merge-on-read needs maintenance.** Reads slow down until compaction runs.
- **The 2-hour lookback is a judgment call**, not a measured value.
- **Batch, not real time.** Latency is one run; CDC is the planned answer.
- **One machine.** Docker on a laptop limits scale; the same code targets S3 and Snowflake later.
