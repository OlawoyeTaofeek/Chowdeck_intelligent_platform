-- Active: 1796587745618@@127.0.0.1@3306@lakehouse
SHOW CATALOGS;
SHOW SCHEMAS FROM lakehouse;

-- Now query the orders table in the sandbox schema inside the S3 Bucket
SELECT * FROM lakehouse.sandbox.orders_smoke LIMIT 10;

SELECT order_status, 
       count(*) AS orders
FROM lakehouse.sandbox.orders_smoke 
GROUP BY 1
ORDER BY 2 DESC;

SELECT order_status, count(*) AS orders
FROM lakehouse.sandbox.orders_smoke
GROUP BY 1
ORDER BY 2 DESC;

-- Now querying the orders table in the postgres catalog
SELECT * FROM postgres.app.orders LIMIT 10; 

SELECT *
FROM postgres.app.orders WHERE order_status = 'cancelled' LIMIT 10;

CREATE TABLE lakehouse.sandbox.restaurants_test (
    restaurant_id  bigint,
    name           varchar,
    city           varchar,
    rating         decimal(3, 2),
    created_at     timestamp(6) with time zone
)
WITH (
    format       = 'PARQUET',
    partitioning = ARRAY['city']          -- Iceberg partitioning
);

INSERT INTO lakehouse.sandbox.restaurants_test
VALUES (1, 'Mama Put', 'Lagos', 4.50, current_timestamp);

SELECT * FROM lakehouse.sandbox.restaurants_test;

/*
How To create Catalog

CREATE CATALOG lakehouse USING iceberg
WITH (
    "iceberg.catalog.type" = 'rest',
    "iceberg.rest-catalog.uri" = 'http://polaris:8181/api/catalog',
    "iceberg.rest-catalog.warehouse" = 'chowdeck',
    "iceberg.rest-catalog.security" = 'OAUTH2',
    "iceberg.rest-catalog.oauth2.server-uri" = 'http://polaris:8181/api/catalog/v1/oauth/tokens',
    "iceberg.rest-catalog.oauth2.credential" = '<client-id>:<client-secret>',
    "iceberg.rest-catalog.oauth2.scope" = 'PRINCIPAL_ROLE:ALL',
    "iceberg.rest-catalog.oauth2.token-refresh-enabled" = 'true',
    "fs.s3.enabled" = 'true',
    "s3.endpoint" = 'http://minio:9000',
    "s3.path-style-access" = 'true',
    "s3.region" = 'us-east-1',
    "s3.aws-access-key" = '<minio-access-key>',
    "s3.aws-secret-key" = '<minio-secret-key>'
);

*/

CREATE SCHEMA lakehouse.sales
WITH (
    location = 's3://lakehouse/iceberg/sales/'
);

DROP TABLE IF EXISTS lakehouse.sales.daily_orders;

CREATE TABLE IF NOT EXISTS lakehouse.sales.daily_orders AS
SELECT date(created_at) AS order_day, count(*) AS orders
FROM postgres.app.orders
GROUP BY 1;
-- files: s3://lakehouse/iceberg/sales/daily_orders-<id>/

USE lakehouse.sales;

SELECT *
FROM lakehouse.sales.daily_orders
ORDER BY order_day DESC
LIMIT 10;

CREATE TABLE lakehouse.sales.customers (
    customer_id   BIGINT,
    email         VARCHAR,
    country       VARCHAR,
    created_at    TIMESTAMP(6) WITH TIME ZONE
);

DROP TABLE IF EXISTS lakehouse.sales.orders;

CREATE TABLE lakehouse.sales.orders (
    order_id      BIGINT,
    customer_id   BIGINT,
    status        VARCHAR,
    amount        DECIMAL(12, 2),
    order_ts      TIMESTAMP(6) WITH TIME ZONE
)
WITH (
    format      = 'PARQUET',                       -- PARQUET (default), ORC, or AVRO
    partitioning = ARRAY['month(order_ts)', 'bucket(customer_id, 16)'],
    sorted_by   = ARRAY['customer_id'],           -- optional write-time sort
    location    = 's3://lakehouse/iceberg/sales/orders'  -- optional
);


INSERT INTO lakehouse.sales.orders
SELECT order_id, customer_id, order_status, total_amount, created_at
FROM postgres.app.orders;

-- inspect what Iceberg made
SELECT partition, record_count, file_size_in_bytes
FROM lakehouse.sales."orders$files";


CREATE TABLE lakehouse.sales.orders_2026
WITH (
    format       = 'PARQUET',
    partitioning = ARRAY['day(order_date)']
)
AS
SELECT
    order_id,
    customer_id,
    order_status,
    total_amount,
    created_at,
    CAST(created_at AS DATE) AS order_date
FROM postgres.app.orders
WHERE YEAR(created_at) = 2026;

-- How many files, rows and MB per partition? (spot small files)
SELECT partition, count(*) AS files, sum(record_count) AS rows,
       round(sum(file_size_in_bytes) / 1024.0 / 1024, 2) AS mb
FROM lakehouse.sales."orders$files"
GROUP BY partition
ORDER BY partition;

-- Whole table in one line
SELECT count(*) AS files, sum(record_count) AS rows,
       round(avg(file_size_in_bytes) / 1024.0, 1) AS avg_kb
FROM lakehouse.sales."orders$files";

ALTER TABLE lakehouse.sales.orders EXECUTE optimize;


SELECT committed_at, operation,
       element_at(summary, 'added-records')   AS added_rows,
       coalesce(CAST(element_at(summary, 'deleted-records') AS bigint), 0) AS deleted_rows,
       element_at(summary, 'total-records')   AS total_rows,
       element_at(summary, 'total-data-files') AS total_files
FROM lakehouse.sales."orders$snapshots"
ORDER BY committed_at;


-- the very first snapshot
SELECT snapshot_id FROM lakehouse.sales."orders$snapshots"
ORDER BY committed_at LIMIT 1;

-- the version just before the current one
SELECT parent_id FROM lakehouse.sales."orders$snapshots"
WHERE snapshot_id = (SELECT snapshot_id FROM lakehouse.sales."orders$refs" WHERE name = 'main');

-- the version that was current at a given moment
SELECT snapshot_id FROM lakehouse.sales."orders$history"
WHERE made_current_at <= TIMESTAMP '2026-12-07 03:33:55 UTC'
ORDER BY made_current_at DESC LIMIT 1;

SELECT *
FROM lakehouse.sales.orders
WHERE order_id = 167;

SELECT committed_at, snapshot_id, parent_id, operation, summary
FROM lakehouse.sales."orders$snapshots"
ORDER BY committed_at DESC;

UPDATE lakehouse.sales.orders
SET status = 'cancelled'
WHERE order_id = 167;

DROP TABLE IF EXISTS lakehouse.sales.orders_snapshot;

CREATE TABLE lakehouse.sales.orders_snapshot AS
SELECT *
FROM lakehouse.sales.orders FOR VERSION AS OF 4581979757433763508;


SELECT *
FROM lakehouse.sales.orders_snapshot
WHERE order_id = 167
ORDER BY order_ts DESC;

-- Trino
/*
SELECT * FROM lakehouse.sales.orders FOR VERSION AS OF 8954597067493422955;

SELECT count(*) FROM lakehouse.sales.orders FOR VERSION AS OF 6320078409460186462;   -- 0 (the empty CREATE)
SELECT count(*) FROM lakehouse.sales.orders FOR VERSION AS OF 4581979757433763508;   -- 2954
*/

EXPLAIN ANALYZE
SELECT status, count(*)
FROM lakehouse.sales.orders
WHERE customer_id = 42
GROUP BY 1;

EXPLAIN
SELECT order_status, count(*)
FROM postgres.app.orders
WHERE country_code = 'NG'
GROUP BY 1;

/*
WHERE created_at >= DATE '2026-09-01'                         -- not '2026-09-01'
WHERE created_at >= TIMESTAMP '2026-09-01 00:00:00 UTC'
date_trunc('week', created_at)                                -- start of the week
date_diff('minute', ordered_at, completed_at)                 -- difference in minutes
created_at + INTERVAL '7' DAY
created_at AT TIME ZONE 'Africa/Lagos'                        -- convert to local time
*/

WITH r AS (
    SELECT r.country_code, r.restaurant_name, sum(o.total_amount) AS revenue
    FROM postgres.app.orders o
    JOIN postgres.app.restaurants r ON r.restaurant_id = o.restaurant_id
    WHERE o.order_status = 'delivered'
    GROUP BY 1, 2
)
SELECT *
FROM (
   SELECT *, 
          rank() OVER (PARTITION BY country_code ORDER BY revenue DESC) AS rk 
   FROM r)
WHERE rk <= 2
ORDER BY country_code, rk;