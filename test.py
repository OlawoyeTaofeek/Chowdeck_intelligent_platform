import os
from urllib.parse import quote_plus

import dlt
from dlt.destinations import filesystem
from dlt.sources.sql_database import sql_database

from dotenv import load_dotenv
load_dotenv()

# ---------------------------------------------------------------------------
# CONFIGURATION
# Non-secret settings live here. Secrets come from environment variables,
# which you load from .env before running (see the command below).
# ---------------------------------------------------------------------------

# Postgres (the source)
PG_HOST = "localhost"
PG_PORT = os.environ.get("POSTGRES_PORT", "5432")
PG_DB = os.environ.get("POSTGRES_DB", "chowdeck")
PG_USER = os.environ.get("POSTGRES_USER", "chowdeck")
PG_PASSWORD = os.environ["POSTGRES_PASSWORD"]

# MinIO (the destination) - pipeline user, not root
MINIO_ENDPOINT = f"http://localhost:{os.environ.get('MINIO_API_PORT', '9000')}"
MINIO_ACCESS_KEY = os.environ["MINIO_LAKEHOUSE_ACCESS_KEY"]
MINIO_SECRET_KEY = os.environ["MINIO_LAKEHOUSE_SECRET_KEY"]
BUCKET = "landing"

# Which Postgres tables to load - change these to your real table names
TABLES = ["orders"]

# ---------------------------------------------------------------------------
# SOURCE: Postgres
# quote_plus escapes special characters in the password, such as @ or :
# ---------------------------------------------------------------------------
conn_string = (
    f"postgresql://{PG_USER}:{quote_plus(PG_PASSWORD)}"
    f"@{PG_HOST}:{PG_PORT}/{PG_DB}"
)
source = sql_database(
    credentials=conn_string, 
    schema='app').with_resources(*TABLES)

# ---------------------------------------------------------------------------
# DESTINATION: MinIO via the S3-compatible filesystem destination
# ---------------------------------------------------------------------------
destination = filesystem(
    bucket_url=f"s3://{BUCKET}",
    credentials={
        "aws_access_key_id": MINIO_ACCESS_KEY,
        "aws_secret_access_key": MINIO_SECRET_KEY,
        "endpoint_url": MINIO_ENDPOINT,
    },
)

# ---------------------------------------------------------------------------
# PIPELINE: the runner
# ---------------------------------------------------------------------------
pipeline = dlt.pipeline(
    pipeline_name="chowdeck_to_landing",
    destination=destination,
    dataset_name="chowdeck",  # becomes the folder inside the bucket
)

# RUN: extract, normalize, load
print(pipeline.run(source, loader_file_format="parquet"))