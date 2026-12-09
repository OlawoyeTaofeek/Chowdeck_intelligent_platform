SELECT count(*), count(DISTINCT order_id), max(updated_at)
FROM read_parquet('s3://landing/app/orders/*.parquet');