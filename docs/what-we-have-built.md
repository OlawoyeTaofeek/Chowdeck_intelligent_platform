# What We Have Built So Far

A walkthrough of the Chowdeck Intelligence Platform **as it exists today**: every piece, why it is
there, how it connects to the rest, and how to see it working.

The [README](../README.md) describes the full vision (the target). This file only describes what
has been **built and run**. Update it at the end of every phase; it doubles as a script outline for
the YouTube episodes.

> Status date: 2026-12-04

---

## Contents

1. [The big picture](#1-the-big-picture)
2. [Phase 1: the source database](#2-phase-1-the-source-database)
3. [Phase 2: the synthetic data generator](#3-phase-2-the-synthetic-data-generator)
4. [Phase 3: the local platform in Docker](#4-phase-3-the-local-platform-in-docker)
5. [Storage: MinIO](#5-storage-minio)
6. [The Iceberg catalog: Apache Polaris](#6-the-iceberg-catalog-apache-polaris)
7. [Processing: Spark](#7-processing-spark)
8. [Data lineage: OpenLineage + Marquez](#8-data-lineage-openlineage--marquez)
9. [Metadata catalog: OpenMetadata](#9-metadata-catalog-openmetadata)
10. [BI and the local warehouse: Metabase and DuckDB](#10-bi-and-the-local-warehouse-metabase-and-duckdb)
11. [Running it: profiles, commands, URLs](#11-running-it-profiles-commands-urls)
12. [Notebooks: how to open and run them](#12-notebooks-how-to-open-and-run-them)
13. [Problems we hit and how we solved them](#13-problems-we-hit-and-how-we-solved-them)
14. [What is verified and what is not yet](#14-what-is-verified-and-what-is-not-yet)
15. [What comes next](#15-what-comes-next)
16. [Glossary](#16-glossary)
17. [Talking about it (CV, LinkedIn, YouTube)](#17-talking-about-it-cv-linkedin-youtube)

---

## 1. The big picture

A food-delivery company (modelled on Chowdeck) has an operational database. Customers order from
restaurants, riders deliver, people pay and leave reviews. The platform's job is to turn that
operational data into analytics, machine-learning features and an AI assistant that answers
business questions.

```mermaid
flowchart LR
    GEN[Data generator<br/>Python] -->|weekly batches| PG[(PostgreSQL<br/>source: app schema)]
    PG -->|dlt - next step| LAND[MinIO<br/>s3://landing]
    PG -->|JDBC - smoke test today| SPARK
    LAND --> SPARK[Spark 4.1<br/>cluster]
    SPARK -->|Iceberg tables| LAKE[MinIO<br/>s3://lakehouse/iceberg]
    SPARK <-->|which tables exist,<br/>which snapshot is current| POL[Polaris<br/>Iceberg REST catalog]
    SPARK -->|OpenLineage events| MQ[Marquez<br/>lineage]
    LAKE --> DUCK[DuckDB + dbt<br/>later]
    DUCK --> MB[Metabase]
    OM[OpenMetadata<br/>data catalog] -.->|ingests metadata, later| PG
    OM -.-> POL
```

Solid lines exist today. Dotted lines and "later" boxes are the next phases.

The design follows the **lakehouse** pattern: cheap object storage holds open-format tables
(Apache Iceberg), and any engine (Spark, DuckDB, Trino, Snowflake) can read them through a shared
catalog. Nothing is locked into one vendor.

---

## 2. Phase 1: the source database

**What:** PostgreSQL 17, schema `app`, 19 tables: countries, cities, zones, customers and their
addresses, restaurants, menus, riders, orders, order items, payments, deliveries, reviews,
fee/tax/commission configuration and so on. The full model is in
[data-model.md](data-model.md) and the diagram in [erd/](erd/).

**How it is built:** with SQL **migrations** in `sql/postgres/` (`001_extensions.sql` to
`013_loader_updated_at.sql`), applied in order by our own runner:

```bash
make migrate          # apply pending migrations
make migrate-status   # applied / pending / changed
```

**Why migrations and not one big script:** a real company never drops and recreates its
production database. It changes it step by step. Each migration is applied once and recorded with a
**checksum**. If someone edits an already-applied file, the runner refuses. That is the rule real
teams use: *never edit a migration that has run; add a new one.*

**Worth pointing out on camera:**
- Every table has `created_at` / `updated_at`; a trigger keeps `updated_at` current. That column is
  what incremental pipelines (dlt, dbt) use later to pick up only new or changed rows.
- Migration 013 lets the data loader write *simulated* timestamps (for example "2026-09-14")
  instead of the wall-clock time, so the history looks real.

---

## 3. Phase 2: the synthetic data generator

**What:** a Python package, `src/chowdeck_intelligent_platform/data_generation/`, that creates a
realistic food-delivery business and loads it into Postgres.

```bash
make generate PROFILE=small          # everything (12 simulated weeks)
make generate PROFILE=small UNTIL=2  # only the first 2 weeks
make generate-next                   # load the next week (what a scheduler runs)
make generate-fresh                  # empty the tables and start again
make generate-dry                    # generate + validate in memory, touch nothing
```

### How it works

1. **Reference data first:** countries (NG, GH, KE, ZA, RW, UG), cities with launch dates,
   neighbourhoods, delivery zones, fees, VAT, service charges, commission tiers.
2. **Population:** customers (they sign up only after their city launched), addresses,
   restaurants with menus and prices in local currency, riders.
3. **Orders in weekly time batches** (simulation runs Sep to Nov 2026). Each order gets a lifecycle:
   placed → accepted → preparing → ready → out for delivery → delivered. A share of orders are
   cancelled by the customer, rejected by the restaurant, fail payment, fail delivery or are
   refunded. Orders still "in flight" at the end of a batch keep an open status and finish in a
   later batch. That is deliberate: it creates **late-arriving data**, a real problem that the
   incremental pipelines must handle.
4. Payments, deliveries (distance-based, max 10 km, vehicle speed) and reviews follow from each
   order.

### Engineering properties (good interview material)

| Property | What it means | How |
|---|---|---|
| **Deterministic** | Same seed gives exactly the same data | Every random stream is seeded from a SHA-256 of (seed, label) |
| **Idempotent** | Re-running a batch does not duplicate rows | Each batch is one transaction: delete its IDs, then bulk insert with `COPY` |
| **Resumable** | A crash halfway does not corrupt anything | Progress is saved in `data/generated/generation_state.json`; IDs are allocated per batch, so a retry reuses the same IDs |
| **Realistic** | Numbers look like a real business | Order times follow meal peaks and weekdays; popular dishes follow a Zipf curve; prices, VAT and commission use real formulas |
| **Planted patterns** | There is something for analytics/ML to find | Late deliveries get lower ratings (3.0 vs 3.9 average), so a model *can* learn it |

We checked the realism after the first load and fixed what was wrong. Reviews were too frequent,
delivery distances too long and baskets too big. Lagos now shows median delivery about 43 min and
average order value about NGN 13.5k.

**Current state:** the database holds weeks 1 to 4 of 12, loaded as two batches plus two
`generate-next` runs, to mimic a live system.

---

## 4. Phase 3: the local platform in Docker

Everything runs from one file, `docker-compose.yml`. Every service only listens on `127.0.0.1`, so
nothing is exposed to your network. Passwords come from `.env` (never committed; `.env.example` is
the template).

| Service | Image / version | Job |
|---|---|---|
| `postgres` | postgres 17 | Source operational DB |
| `pgadmin` | pgAdmin 9.9 | UI for Postgres |
| `minio` + `minio-init` | MinIO (pgsty build) | S3-compatible storage + bucket/user setup |
| `metabase` + `metabase-db` | Metabase v0.65.8 | Dashboards |
| `duckdb` | DuckDB 2.0.1 (built here) | Local analytical engine (on demand) |
| `platform-db` | postgres 17 | The platform's own metadata (Polaris, Marquez, OpenMetadata) |
| `polaris` + `polaris-bootstrap` + `polaris-init` | Apache Polaris 1.9.1 | Iceberg REST catalog |
| `spark-master`, `spark-worker`, `spark-history`, `spark-connect`, `jupyter` | Spark 4.1.4 + Iceberg 1.12 (built here) | Processing |
| `marquez-api`, `marquez-web` | Marquez 0.51.1 | Data lineage |
| `openmetadata`, `openmetadata-search`, `openmetadata-migrate` | OpenMetadata 2.1.1, Elasticsearch 9.3 | Metadata / data catalog |

### Patterns used across the file (and why)

- **One-shot "init" containers** (`minio-init`, `polaris-bootstrap`, `polaris-init`,
  `openmetadata-migrate`): they run a setup step, exit, and the main services wait for them with
  `depends_on: condition: service_completed_successfully`. Each is **idempotent**: running
  `make up` again does not break anything; they detect "already exists" and skip.
- **Healthchecks everywhere**, so `make up` (which runs `docker compose up --wait`) only returns
  once services are actually ready, not just started.
- **Least privilege:** the pipelines use a MinIO user `lakehouse`, not the MinIO admin. Each
  platform service gets its own database and DB user in `platform-db`.
- **Separate metadata databases:** BI settings (Metabase), catalog state (Polaris), lineage
  (Marquez) and the source data never share a database. Breaking one cannot corrupt another.
- **Compose profiles:** heavy services only start when asked (see [section 11](#11-running-it-profiles-commands-urls)).

---

## 5. Storage: MinIO

**What:** an S3-compatible object store. Code written against MinIO works against Amazon S3 with
only the endpoint changed. That is what makes the later AWS phase a configuration change, not a
rewrite.

Two buckets, created by `minio-init`:

| Bucket | Holds | Written by |
|---|---|---|
| `landing` | Raw extracts from Postgres (Parquet), exactly as they arrived | dlt (next step) |
| `lakehouse` | Iceberg tables under `iceberg/` (bronze, silver, gold) | Spark (via Polaris) |

`lakehouse` has **versioning** on, so an accidental overwrite can be recovered.

Logins (from `.env`): the console at http://127.0.0.1:9001 uses `MINIO_ROOT_USER` /
`MINIO_ROOT_PASSWORD`. Pipelines use `MINIO_LAKEHOUSE_ACCESS_KEY` / `MINIO_LAKEHOUSE_SECRET_KEY`.

---

## 6. The Iceberg catalog: Apache Polaris

This is the part people most often misunderstand, so it is worth a whole segment of a video.

### Iceberg is a table *format*, not a server

An Iceberg table is just files in MinIO:

```
s3://lakehouse/iceberg/sandbox/orders_smoke/
├── data/        ← Parquet files with the rows
└── metadata/    ← JSON + Avro files: schema, partitions, list of snapshots, which data files belong to each
```

Spark writes these files with the Iceberg library (a jar). This gives a folder of Parquet files
database features: **ACID commits, schema evolution, time travel, hidden partitioning**.

### Why a catalog is needed

Every commit writes a *new* metadata file. Something must hold the single answer to "which
metadata file is the current version of `bronze.orders`?" That is the **catalog**. If two engines
asked two different places, they would see different versions of the same table.

### Why Polaris

| Option | Verdict |
|---|---|
| Hadoop (file-based) catalog | Not safe on object storage; Spark-only |
| JDBC catalog | Simple, but DuckDB cannot read it and nothing in the cloud uses it |
| `iceberg-rest-fixture` | A test fixture, not meant for real use |
| **Polaris (REST catalog)** | Any engine can use it; **Snowflake Open Catalog *is* Polaris**, so our Snowflake phase uses the same API |

### How it is set up here

1. `polaris-bootstrap` (one-shot) creates Polaris's tables in `platform-db` (database `polaris`,
   schema `polaris`) and the **root principal** with the client id/secret from `.env`
   (`POLARIS_ROOT_CLIENT_ID`, `POLARIS_ROOT_CLIENT_SECRET`).
2. `polaris` serves the Iceberg REST API at http://127.0.0.1:8181/api/catalog.
3. `polaris-init` (one-shot, script `docker/polaris/init.sh`):
   - creates the catalog **`chowdeck`**, stored at `s3://lakehouse/iceberg`;
   - grants `CATALOG_MANAGE_CONTENT` (create/write tables) to the `catalog_admin` role;
   - creates the namespaces **`bronze`**, **`silver`**, **`gold`**.

**Credentials detail:** in AWS, Polaris would hand each engine short-lived, table-scoped
credentials (credential vending via STS). MinIO has no STS, so the catalog is set to
`stsUnavailable: true`. Spark then reads and writes files with its own `lakehouse` MinIO user, and
Polaris only manages the metadata. The cloud phase is where credential vending gets switched on.

**Naming:** in Spark the catalog is called `lakehouse`, so tables are `lakehouse.bronze.orders`,
`lakehouse.silver.orders` and so on.

---

## 7. Processing: Spark

One custom image, `docker/spark/Dockerfile` (official Spark 4.1.4 image plus jars), runs every
Spark role.

**Why Spark 4.1 and not 4.3:** Iceberg 1.12 only ships a runtime up to Spark 4.1. The engine has to
match what the table format supports. Same reason the project venv pins `pyspark[connect]==4.1.4`.

**Jars added:**

| Jar | Why |
|---|---|
| `iceberg-spark-runtime-4.1` + `iceberg-aws-bundle` | Read/write Iceberg tables, talk to Polaris and S3 |
| `hadoop-aws` + `s3-transfer-manager` | Read raw files with `s3a://` (e.g. dlt output in `landing`). The AWS SDK comes from the Iceberg bundle, which saves a 600 MB download |
| `openlineage-spark` | Sends lineage events to Marquez automatically |
| `postgresql` JDBC | Read the source DB directly |

### The roles (containers)

```mermaid
flowchart LR
    NB[Your notebook<br/>VS Code or JupyterLab] -->|Spark Connect<br/>gRPC :15002| SC[spark-connect<br/>the driver]
    SC -->|asks for executors| M[spark-master<br/>:8090]
    M --> W[spark-worker<br/>4 cores, 3 GB<br/>:8091]
    SC -->|tasks| W
    SC -->|event log| EV[(spark_events volume)]
    EV --> H[spark-history<br/>:18080]
```

- **spark-master:** the cluster manager. It knows which workers exist and hands their cores to
  applications.
- **spark-worker:** runs the **executors**, the processes that actually read, transform and write
  data.
- **spark-connect:** a long-running **driver** that accepts work over the network (Spark Connect,
  new in Spark 3.4+). Your notebook only sends a *plan* of what to do; the cluster does the work.
  This lets a notebook in VS Code on Windows use the Linux cluster without a local Java/Spark
  install.
- **jupyter:** JupyterLab in the browser, using the same Spark Connect server.
- **spark-history:** keeps the Spark UI of every application *after* it finished (from event logs).

Each application gets at most 2 of the worker's 4 cores (`spark.cores.max=2`), so a notebook
session and a batch job can run at the same time.

### Seeing what Spark is doing

| UI | URL | Use it to see |
|---|---|---|
| Driver UI | http://127.0.0.1:4040 | Live jobs, stages, tasks, SQL query plans of the Spark Connect session |
| Master UI | http://127.0.0.1:8090 | Workers, running and completed applications |
| Worker UI | http://127.0.0.1:8091 | Executors on the worker and their logs |
| History Server | http://127.0.0.1:18080 | Any finished application, same views as 4040 |

All shared settings live in `docker/spark/spark-defaults.conf`. The container entrypoint
(`docker/spark/entrypoint.sh`) adds the Polaris credential from the environment at start-up, so no
secret is ever written in the repo.

---

## 8. Data lineage: OpenLineage + Marquez

**Lineage** answers "where did this table come from, and what breaks if I change it?"

- **OpenLineage** is an open standard: tools emit a JSON event at the start and end of every job
  run, listing input and output datasets.
- **Marquez** is the reference server that stores those events and draws the graph.

The Spark image has the OpenLineage listener switched on (`spark.extraListeners`), so **every**
Spark job reports itself with no code changes. After the smoke notebook runs, Marquez shows
`postgres app.orders → Spark job → lakehouse sandbox.orders_smoke`. Airflow and dbt speak
OpenLineage too, so later the graph will run end to end: source → landing → bronze → silver →
gold → dbt marts → dashboards.

- UI: http://127.0.0.1:3001 (namespace `chowdeck`)
- API: http://127.0.0.1:5000 (tools on your machine send events here)

Marquez stores its data in `platform-db` (database `marquez`). Its config is
`docker/marquez/marquez.yml`.

If Marquez is not running, Spark logs a warning and carries on. Lineage never blocks a job.

---

## 9. Metadata catalog: OpenMetadata

Polaris is a *technical* catalog: engines use it to find table files. **OpenMetadata** is the
*human* catalog, the place where people discover data:

- search across every table (Postgres, Iceberg, dbt models, dashboards);
- descriptions, owners, tags (PII, sensitive), glossary terms;
- data quality results and profiling;
- lineage (it can also show lineage, including from dbt).

Set-up here:
- `openmetadata-search`: Elasticsearch 9.3, which powers search;
- `openmetadata-migrate`: one-shot, creates/updates its schema in `platform-db`;
- `openmetadata`: server + UI at http://127.0.0.1:8585.

Default login: `admin@open-metadata.org` / `admin`. **Change it** in Settings after first
login.

We deliberately left out OpenMetadata's bundled Airflow "ingestion" container
(`PIPELINE_SERVICE_CLIENT_ENABLED=false`). It would be a second Airflow just for metadata. Instead,
metadata ingestion (`metadata ingest -c config.yaml`) will run as tasks in **our** Airflow later.
Until then, connectors can still be explored in the UI.

---

## 10. BI and the local warehouse: Metabase and DuckDB

- **Metabase** (http://127.0.0.1:3000) is ready but has no dashboards yet. It will read the gold
  layer / dbt marts. Its own settings live in a separate `metabase-db`.
- **DuckDB** is an embedded analytical database (a library, not a server), so it runs on demand:
  `make duckdb` opens a shell on `data/warehouse/chowdeck.duckdb` that can already query
  `s3://landing` and `s3://lakehouse` in MinIO. This is where dbt will build the marts.

---

## 11. Running it: profiles, commands, URLs

The stack is split into **compose profiles**, because everything at once needs about 12 GB of the
16 GB Docker has:

| Command | Starts | Approx. RAM |
|---|---|---|
| `make up` | Core: Postgres, pgAdmin, MinIO, Metabase, platform-db, Polaris | 3 GB |
| `make up-spark` | Core + Spark cluster, History Server, Spark Connect, JupyterLab | +4-5 GB |
| `make up-lineage` | Core + Marquez | +0.3 GB |
| `make up-metadata` | Core + OpenMetadata + Elasticsearch | +3 GB |
| `make up-all` | Everything | 11-12 GB |
| `make down` | Stops everything, every profile (data kept) | |
| `make urls` | Prints every UI address | |
| `make ps` / `make logs SERVICE=polaris` | Status / logs | |
| `make spark-sql` | Spark SQL shell on the cluster | |
| `make jupyter-token` | JupyterLab URL with its token | |
| `make platform-psql` | psql into the platform DB | |

Typical recording session: `make up-spark` and `make up-lineage`, plus `make up-metadata` only for
the catalog episode.

---

## 12. Notebooks: how to open and run them

Notebooks live in `notebooks/` and are for **exploring and proving things**. The rule: real
transformation logic goes into the Python package (`src/...`), the notebook imports and calls it,
and Airflow later runs the *same* code with `spark-submit`. Nothing gets copy-pasted from notebook
to pipeline.

### Option A: VS Code (recommended)

1. Start Spark: `make up-spark` (and `make up-lineage` to see lineage).
2. Make sure the venv has the client: `uv sync --system-certs` (installs `pyspark[connect]==4.1.4`
   and `ipykernel`).
3. In VS Code, install the **Jupyter** extension (Microsoft) if you do not have it.
4. Open `notebooks/00_spark_iceberg_smoke.ipynb`.
5. Top right, **Select Kernel → Python Environments →** `.venv` (Python 3.11, the project venv).
6. **Run All.** The first cell connects to `sc://127.0.0.1:15002`, read from `SPARK_REMOTE` in
   `.env`.
7. While it runs, keep http://127.0.0.1:4040 open in a browser to watch the jobs.

### Option B: JupyterLab in the browser

Open http://127.0.0.1:8888 and paste the token (`JUPYTER_TOKEN` in `.env`, or run
`make jupyter-token`). The `notebooks/` folder is mounted, so it is the same files.

You can also point VS Code at this server: **Select Kernel → Existing Jupyter Server →** paste the
URL with the token.

### What the smoke notebook proves

| Step | What happens | Where to see it |
|---|---|---|
| Connect | Notebook → Spark Connect → cluster | 8090: app `chowdeck-spark-connect` |
| Catalog | List namespaces from Polaris | `bronze`, `silver`, `gold`, `sandbox` |
| Read | `app.orders` from Postgres over JDBC (host `postgres`, because the read runs on the cluster) | 4040: Jobs tab |
| Write | Iceberg table `lakehouse.sandbox.orders_smoke`, partitioned by day | MinIO: `lakehouse/iceberg/sandbox/orders_smoke/` |
| Metadata | `.snapshots` and `.files` metadata tables | notebook output |
| Time travel | Delete cancelled orders, then read `VERSION AS OF` the first snapshot | counts differ |
| Lineage | Automatic | Marquez: `chowdeck` namespace |

---

## 13. Problems we hit and how we solved them

Real problems, real fixes. This is good material for videos, because it is what the job actually
looks like.

| Problem | Cause | Fix |
|---|---|---|
| Docker builds failed with `unable to get local issuer certificate` | Avast antivirus intercepts HTTPS and re-signs it with its own root certificate, which Linux containers do not trust | Export the Avast root CA to `docker/certs/` (git-ignored); our images add every `.crt` there to their trust store. `uv` needs `--system-certs` for the same reason |
| `minio/minio` image tags not found | MinIO stopped publishing official images to Docker Hub | Use `pgsty/minio`, a maintained build of the same open-source server, with pinned tags |
| Spark 4.3 is out, but no Iceberg runtime for it | Iceberg 1.12 supports up to Spark 4.1 | Pin Spark 4.1.4 everywhere (image and venv) |
| Polaris bootstrap: `no schema has been selected to create in` | Polaris tells the JDBC driver to use schema `POLARIS_SCHEMA` and expects it to exist | Create schema `polaris` at DB init and set `currentSchema=polaris` in the JDBC URL |
| Marquez image has the DB password hard-coded in its config | The bundled `marquez.dev.yml` is for demos | Mount our own `docker/marquez/marquez.yml` reading the password from the environment |
| Shell scripts break when the repo is cloned on Windows | Git converts line endings to CRLF; bash in Linux fails on `\r` | `.gitattributes` forces LF for `*.sh` and `docker/**` |
| `docker compose down` left Spark/Marquez running | Services in profiles are ignored unless the profile is named | `make down/ps/logs` pass every profile |
| Generator: reviews about 50% of orders, deliveries over 13 km, baskets too big | First-draft probabilities | Tuned rates, 10 km delivery radius, smaller basket weights; re-validated |

---

## 14. What is verified and what is not yet

Verified working (2026-12-04):
- Postgres with all migrations, data weeks 1-4, generator tests passing.
- MinIO buckets and pipeline user; a DuckDB → MinIO round trip.
- Metabase UI.
- platform-db with the polaris, marquez and openmetadata databases.
- Polaris: bootstrap, catalog `chowdeck`, grants, namespaces. Both one-shots re-run cleanly.
- Marquez API and UI.
- OpenMetadata 2.1.1 server, search, and admin login.
- Spark: all five containers healthy; the smoke notebook ran end to end through JupyterLab:
  - 2,954 orders read from Postgres and written as Iceberg `lakehouse.sandbox.orders_smoke`:
    21 Parquet files, partitioned by day, in `s3://lakehouse/iceberg/sandbox/`;
  - snapshots and files metadata tables;
  - time travel: 2,647 rows after deleting cancelled orders, 2,954 as of the first snapshot.
- Lineage arrived in Marquez automatically: job
  `atomic_replace_table_as_select.sandbox_orders_smoke`, input `chowdeck.app.orders` (namespace
  `postgres://postgres:5432`), output `iceberg/sandbox/orders_smoke`.
- The History Server lists the `chowdeck-spark-connect` application.

Not yet verified:
- Running the notebook from VS Code on the host venv. The same code is proven in JupyterLab, and
  this only needs `uv sync` to finish installing `pyspark[connect]==4.1.4` and `ipykernel`.

---

## 15. What comes next

1. **Ingestion with dlt:** Postgres `app.*` → `s3://landing` as Parquet, incremental on
   `updated_at` with a lookback window (for the late-arriving orders), as the `lakehouse` user.
2. **Bronze/silver/gold with Spark:** code in `src/.../lakehouse/`, explored in notebooks, Iceberg
   `MERGE INTO` for upserts.
3. **dbt on DuckDB** (reading Iceberg through Polaris) for marts and ML features.
4. **Airflow:** one DAG: `generate-next` → dlt → Spark (`spark-submit`) → dbt → OpenMetadata
   ingestion, all emitting OpenLineage.
5. **Metabase dashboards**, then the **AI analytics agent** (questions → SQL → chart +
   explanation).
6. **Cloud:** S3 + Glue/Athena/Redshift, and Snowflake (Open Catalog = Polaris, Snowpipe,
   Snowpipe Streaming via Kafka).

---

## 16. Glossary

| Term | Meaning |
|---|---|
| **Lakehouse** | Data lake storage (cheap files) with warehouse features (tables, ACID, SQL) via an open table format |
| **Apache Iceberg** | Open table format: Parquet data files + metadata files that track schema, partitions and snapshots |
| **Snapshot** | The state of an Iceberg table after one commit; enables time travel and rollback |
| **Catalog** | Service that maps a table name to its current metadata file |
| **REST catalog** | The standard HTTP API for Iceberg catalogs; Polaris, Glue, Snowflake Open Catalog and others implement it |
| **Namespace** | A folder of tables in a catalog (like a schema): `bronze`, `silver`, `gold` |
| **Medallion (bronze/silver/gold)** | Raw-as-ingested → cleaned and conformed → business-ready aggregates |
| **Driver / executor** | Spark's planner process / the worker processes that do the data work |
| **Spark Connect** | Client-server protocol: a thin client sends query plans to a remote Spark driver |
| **Event log** | Spark's record of an application's jobs; the History Server replays it as a UI |
| **OpenLineage** | Open standard for job-run lineage events |
| **Idempotent** | Running something twice gives the same result as running it once |
| **Late-arriving data** | Rows that change after the time window they belong to was already processed |
| **Compose profile** | A named group of services that only start when that profile is requested |

---

## 17. Talking about it (CV, LinkedIn, YouTube)

**One-line summary:**
> Built an end-to-end lakehouse platform for a simulated food-delivery business: a deterministic,
> incremental data generator feeding PostgreSQL; Spark 4.1 writing Apache Iceberg tables to
> S3-compatible storage through an Apache Polaris REST catalog; automatic data lineage with
> OpenLineage/Marquez; and a metadata catalog with OpenMetadata. All reproducible with one command.

**CV bullet ideas** (add numbers as they grow):
- Designed a deterministic, idempotent and resumable synthetic data generator (19-table
  PostgreSQL model, 6 markets, weekly incremental batches with late-arriving updates) to simulate a
  production food-delivery system.
- Built a containerised lakehouse (MinIO, Apache Iceberg, Apache Polaris REST catalog,
  Spark 4.1 cluster with Spark Connect) with a medallion layout and least-privilege access.
- Implemented automatic column/job-level lineage with OpenLineage and Marquez, and data discovery
  with OpenMetadata.

**Episode ideas from this phase:**
1. Designing the source model and why migrations are checksummed.
2. Generating realistic data: determinism, idempotency, late-arriving data.
3. Iceberg explained: table format vs catalog, and why Polaris.
4. Spark in Docker: master, worker, Spark Connect, and reading the Spark UI.
5. Lineage for free: OpenLineage + Marquez.
6. The debugging episode: antivirus certificates, missing images, Polaris schemas
   ([section 13](#13-problems-we-hit-and-how-we-solved-them)).
