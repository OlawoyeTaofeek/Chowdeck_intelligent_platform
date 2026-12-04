-- Runs when the DuckDB CLI container starts.
-- MinIO credentials come from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY in the
-- container environment (set from .env by docker-compose), never from this file.

LOAD httpfs;
LOAD aws;
LOAD iceberg;

CREATE OR REPLACE SECRET minio (
    TYPE s3,
    PROVIDER credential_chain,
    CHAIN 'env',
    ENDPOINT 'minio:9000',
    URL_STYLE 'path',
    USE_SSL false,
    REGION 'us-east-1'
);

.print 'DuckDB ready. MinIO buckets: s3://landing and s3://lakehouse'
