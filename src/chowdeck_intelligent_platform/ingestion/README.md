# Ingestion: Postgres → landing zone (dlt)

The first job of the platform. It copies the 19 source tables from Postgres into MinIO as Parquet
files, incrementally. A second job (Spark, `lakehouse/bronze.py`, built next) turns those files
into the Iceberg `bronze` tables.

```
Postgres app.*  --dlt (this package)-->  s3://landing/app/<table>/*.parquet  --Spark-->  lakehouse.bronze.<table>
```

| File | Job |
|---|---|
| `tables.py` | **What** to load: the table list, primary keys, cursor column |
| `pipeline.py` | **How** to load: build the dlt source, run the pipeline, CLI |

## Goal (definition of done)

1. `python -m chowdeck_intelligent_platform.ingestion.pipeline` loads all 19 tables to
   `s3://landing/app/<table>/`. The first run is a full load, every later run is incremental.
2. A second run with no source changes loads only the rows inside the lag window (few or none).
3. After `UPDATE app.orders SET customer_note = 'test' WHERE order_id = 1;` the next run lands
   that order again with a newer `updated_at`.
4. A failed load exits with code 1 and a clear log message. A typo in `--tables` fails before
   anything runs.
5. No secrets, hosts or passwords appear in the code.
6. `make ingest` runs it (add the target to the Makefile).

## Design rules (and why)

| Rule | Why |
|---|---|
| `write_disposition="append"` | Landing is a raw, replayable history. Bronze deduplicates with MERGE. |
| Cursor `updated_at` + `lag` | The triggers bump `updated_at` on every update. The lag re-reads a window to catch transactions that committed late; the duplicates it creates are fine. |
| `backend="pyarrow"`, `reflection_level="full_with_precision"` | Fast, and keeps `numeric(12,2)` money exact |
| Parquet | Typed and columnar; what Spark reads best |
| One pipeline, one resource per table | One state, one `load_id` per run, so bronze can process run by run |
| Tables only in `tables.py` | Adding a table is one line; bronze reuses the same primary keys |
| Config in `.dlt/`, secrets in `.dlt/secrets.toml` or env vars | The code runs unchanged locally, in Docker and in Airflow |

## Config you need

`.dlt/config.toml` (safe to commit):
```toml
[destination.filesystem]
bucket_url = "s3://landing"

[normalize.parquet_normalizer]
add_dlt_load_id = true      # pyarrow data does NOT get _dlt_load_id by default; bronze needs it
```

`.dlt/secrets.toml` (git-ignored, never committed):
```toml
[sources.sql_database]
credentials = "postgresql://<user>:<password>@127.0.0.1:5432/chowdeck"

[destination.filesystem.credentials]
aws_access_key_id = "<MINIO_LAKEHOUSE_ACCESS_KEY>"
aws_secret_access_key = "<MINIO_LAKEHOUSE_SECRET_KEY>"
endpoint_url = "http://127.0.0.1:9000"
region_name = "us-east-1"
```

## Build order

1. `tables.py`: the dataclass fields, `orders` only, `get_tables()`.
2. `pipeline.py`: all functions, then run with `--tables orders`.
3. Look at the files in the MinIO console (http://127.0.0.1:9001), bucket `landing`.
4. Run again, then do the UPDATE test (goals 2 and 3). **Checkpoint: send it for review.**
5. Add the other 18 tables, then the `make ingest` target.

## How to check your work

```powershell
dlt pipeline chowdeck_postgres_to_landing info     # state: the saved updated_at per table
dlt pipeline chowdeck_postgres_to_landing trace    # last run: rows, timings, errors
```

```sql
-- DuckDB (make duckdb): read the landing files straight from MinIO
SELECT count(*), count(DISTINCT order_id), max(updated_at)
FROM read_parquet('s3://landing/app/orders/*.parquet');
```

Expected rows on the first full run: orders 2,954, order_items 4,818, payments 3,157,
deliveries 2,744, menu_items 1,526, reviews 781, customers 131, customer_addresses 138, riders 47,
restaurants 30, neighborhoods 24, the config tables 2-8 each.

## Questions to answer before the review

- What happens if the run crashes halfway? Where does the next run start?
- Why is `lag` not zero? What would it cost to make it 24 hours?
- A new column is added to `app.orders` tomorrow. What happens in landing?
- The data generator re-loads a day with delete-then-COPY and keeps the old `updated_at`.
  If a re-generated row has different values but the same `updated_at`, does the extract see it?
  How would you handle that?
- A row is hard-deleted in Postgres. Does landing ever know? (This is why CDC/Debezium exists.)





Separation of concerns. dlt does one thing, moving data out of Postgres, and is easy to debug. Spark does the table work (MERGE, partitioning, schema evolution), which it's built for and already connected to Polaris and lineage for.
Replay without touching production. If bronze logic has a bug, you rebuild bronze from landing. Postgres isn't queried again.
The extract never breaks on table rules. If Postgres adds or changes a column, dlt still lands the file, and the schema decision happens in Spark, where you control it. A direct-to-Iceberg extract can fail at 2 a.m. because of a schema conflict.
The tooling is mature. Spark + Iceberg + a REST catalog is the most battle-tested combination. dlt's Iceberg support is younger, and fitting it into Polaris is more configuration with less to show for it.
The industry pattern. "Raw files in a landing zone, then table formats from bronze onward" is the classic raw-zone + medallion architecture, and it's easy to explain in an interview.


Interview Answer:
Landing is an immutable raw zone in plain Parquet, so extraction is simple and replayable. Iceberg starts at bronze, where Spark merges and deduplicates into tables registered in the Polaris catalog. Every engine (Spark, Trino, Snowflake) reads those tables by name, from one copy.

Interview phrasing: "PII is classified at ingestion as metadata, and enforced downstream." In your data that means: customers.email, customers.phone, and possibly customer_addresses and orders.delivery_address / latitude / longitude.