-- Active: 1796587745618@@127.0.0.1@3306@lakehouse

-- Practice Trino SQL queries against the lakehouse catalog and postgres catalog.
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

SELECT approx_percentile(date_diff('minute', ordered_at, completed_at), 0.5) AS p50_min,
       approx_percentile(date_diff('minute', ordered_at, completed_at), 0.9) AS p90_min,
       approx_distinct(customer_id) AS customers
FROM postgres.app.orders
WHERE order_status = 'delivered';
-- p50 = 41 min, p90 = 61 min, 124 customers

/*
SELECT transform(ARRAY[1, 2, 3], x -> x * 10);              -- [10, 20, 30]
SELECT filter(ARRAY[5, 50, 500], x -> x > 10);              -- [50, 500]
SELECT order_id, item
FROM (VALUES (1, ARRAY['jollof', 'suya'])) AS t(order_id, items)
CROSS JOIN UNNEST(items) AS u(item);                        -- one row per array element
*/

SHOW CATALOGS;  SHOW SCHEMAS FROM lakehouse;  SHOW TABLES FROM lakehouse.sales;
SHOW CREATE TABLE lakehouse.sales.orders;        -- the DDL, including partitioning
DESCRIBE postgres.app.orders;
SHOW FUNCTIONS LIKE 'date%';                     -- find functions

-- what's running and who is running it
SELECT query_id, "user", state, substr(query, 1, 60) AS query
FROM system.runtime.queries
ORDER BY created DESC LIMIT 10;

-- session settings, for this connection only
SHOW SESSION;
SET SESSION join_distribution_type = 'BROADCAST';

SELECT * FROM system.runtime.nodes;  -- all Trino nodes in the cluster

SELECT * FROM system.runtime.tasks;  -- all tasks for all queries

SELECT * FROM system.runtime.threads;  -- all threads for all tasks

SELECT * FROM system.runtime.memory_pool;  -- memory usage for all threads

SELECT * FROM system.runtime.memory_pool WHERE pool = 'reserved';  -- memory usage for all threads

SELECT * FROM system.runtime.memory_pool WHERE pool = 'general';  -- memory usage for all threads

SELECT * FROM system.runtime.memory_pool WHERE pool = 'revocable';  -- memory usage for all threads


-- 1. Revenue and average order value by country_code and currency for delivered orders. (Check: NG, 2,599 orders, avg ≈ 13,337.90)
SELECT country_code, currency, count(*) AS orders,
       sum(total_amount) AS revenue,
       -- AVG(date_diff('minute', ordered_at, completed_at)) AS avg_delivery_time_min,
       -- Add average order value calculation
         AVG(total_amount) AS avg_order_value
FROM postgres.app.orders
WHERE order_status = 'delivered'
GROUP BY 1, 2
ORDER BY revenue DESC;

-- 2. Cancellation rate by order_channel, as a percentage. Remember the integer division trap.
SELECT order_channel,
       COUNT(*) AS orders,
       SUM(
           CASE
              WHEN order_status = 'cancelled' THEN 1
              ELSE 0
           END 
       ) AS cancelled_orders,
       ROUND(
           SUM(
               CASE
                  WHEN order_status = 'cancelled' THEN 1
                  ELSE 0
               END 
           ) * 100.0 / COUNT(*), 2
       ) AS cancellation_rate_percentage
FROM postgres.app.orders
GROUP BY order_channel
ORDER BY cancellation_rate_percentage DESC;

-- OR
SELECT order_channel,
       round(100 * CAST(count_if(order_status = 'cancelled') AS double) / count(*), 2) AS cancel_rate_pct
FROM postgres.app.orders
GROUP BY order_channel
ORDER BY cancel_rate_pct DESC;

-- 3. Orders per day of week: day_of_week(created_at) or format_datetime(created_at, 'EEEE').
SELECT day_of_week(created_at) AS day_of_week, 
       count(*) AS orders
FROM postgres.app.orders
GROUP BY 1
ORDER BY 1;

SELECT
    format_datetime(created_at, 'EEEE') AS day_name,
    day_of_week(created_at)             AS day_num,
    count(*)                            AS orders
FROM postgres.app.orders
GROUP BY 1, 2
ORDER BY day_num;

SELECT day_of_week(created_at AT TIME ZONE 'Africa/Lagos')              AS dow,
       format_datetime(created_at AT TIME ZONE 'Africa/Lagos', 'EEEE')  AS day_name,
       count(*)                                                       AS orders
FROM postgres.app.orders
GROUP BY 1, 2
ORDER BY 1;

SELECT *
FROM postgres.app.orders
WHERE created_at >= TIMESTAMP '2026-09-01 00:00:00 UTC'
  AND created_at < TIMESTAMP '2026-10-01 00:00:00 UTC';

SELECT *
FROM postgres.app.restaurants;

SELECT *
FROM postgres.app.riders;

SELECT *
FROM postgres.app.deliveries as d
JOIN postgres.app.riders as r 
    ON d.rider_id = r.rider_id
WHERE d.delivered_at IS NOT NULL;

-- 4. Average delivery distance per rider, using postgres.app.deliveries, top 5 riders with rank().
SELECT r.rider_id, r.first_name || ' ' || r.last_name AS rider_name, 
       avg(d.distance_km) AS avg_distance_km,
       rank() OVER (ORDER BY avg(d.distance_km) DESC) AS rk
FROM postgres.app.deliveries as d
JOIN postgres.app.riders as r 
    ON d.rider_id = r.rider_id
WHERE d.delivered_at IS NOT NULL
GROUP BY 1, 2
ORDER BY rk;

WITH per_rider AS (
    SELECT r.rider_id,
           r.first_name || ' ' || r.last_name AS rider,
           r.vehicle_type,
           count(*)                     AS deliveries,
           round(avg(d.distance_km), 2) AS avg_km
    FROM postgres.app.deliveries d
    JOIN postgres.app.riders r ON r.rider_id = d.rider_id
    WHERE d.delivery_status = 'delivered'
    GROUP BY 1, 2, 3
    HAVING count(*) >= 20            -- ignore riders with too few deliveries
)
SELECT *
FROM (SELECT *, rank() OVER (ORDER BY avg_km DESC) AS rk FROM per_rider)
WHERE rk <= 5
ORDER BY rk;

-- 5. Top 3 items per restaurant by quantity, from order_items joined to orders and restaurants.
WITH item_totals AS (
    SELECT
        r.restaurant_id,
        r.restaurant_name,
        oi.item_name,
        sum(oi.quantity) AS total_quantity
    FROM postgres.app.order_items AS oi
    JOIN postgres.app.orders AS o
        ON oi.order_id = o.order_id
    JOIN postgres.app.restaurants AS r
        ON o.restaurant_id = r.restaurant_id
    WHERE o.order_status = 'delivered'
    GROUP BY r.restaurant_id, r.restaurant_name, oi.item_name
),
ranked AS (
    SELECT *,
           rank() OVER (
               PARTITION BY restaurant_id
               ORDER BY total_quantity DESC
           ) AS rk
    FROM item_totals
)
SELECT restaurant_id, restaurant_name, item_name, total_quantity, rk
FROM ranked
WHERE rk <= 3
ORDER BY restaurant_id, rk;

WITH item_qty AS (
    SELECT r.restaurant_name, oi.item_name, sum(oi.quantity) AS qty
    FROM postgres.app.order_items oi
    JOIN postgres.app.orders o      ON o.order_id = oi.order_id
    JOIN postgres.app.restaurants r ON r.restaurant_id = o.restaurant_id
    WHERE o.order_status = 'delivered'
    GROUP BY 1, 2
)
SELECT restaurant_name, item_name, qty, rn
FROM (SELECT *,
             row_number() OVER (PARTITION BY restaurant_name ORDER BY qty DESC, item_name) AS rn
      FROM item_qty)
WHERE rn <= 3
ORDER BY restaurant_name, rn;

-- OR

SELECT *
FROM (
    SELECT r.restaurant_id,
           r.restaurant_name,
           oi.item_name,
           sum(oi.quantity) AS total_quantity,
           rank() OVER (
               PARTITION BY r.restaurant_id
               ORDER BY sum(oi.quantity) DESC
           ) AS rk
    FROM postgres.app.order_items AS oi
    JOIN postgres.app.orders AS o
        ON oi.order_id = o.order_id
    JOIN postgres.app.restaurants AS r
        ON o.restaurant_id = r.restaurant_id
    GROUP BY r.restaurant_id, r.restaurant_name, oi.item_name
) AS t
WHERE rk <= 3
ORDER BY restaurant_id, rk;


-- 6. Run EXPLAIN ANALYZE on exercise 1 and find where the filter happened.
EXPLAIN ANALYZE
SELECT *
FROM (
    SELECT country_code, currency, count(*) AS orders,
           sum(total_amount) AS revenue,
           AVG(total_amount) AS avg_order_value
    FROM postgres.app.orders
    WHERE order_status = 'delivered'
    GROUP BY 1, 2
) AS subquery;

EXPLAIN ANALYZE
SELECT country_code, currency, count(*), round(sum(total_amount), 2), round(avg(total_amount), 2)
FROM postgres.app.orders
WHERE order_status = 'delivered'
GROUP BY 1, 2;

-- Create lakehouse.sandbox.daily_revenue with CTAS from exercise 1 by day, look at its $files and $snapshots, then DROP it.
CREATE TABLE lakehouse.sandbox.daily_revenue AS
SELECT date(created_at) AS order_day, country_code, currency,
         count(*) AS orders,
         sum(total_amount) AS revenue,
         AVG(total_amount) AS avg_order_value
FROM postgres.app.orders
WHERE order_status = 'delivered'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

CREATE TABLE lakehouse.sandbox.daily_revenue_claude_demo
WITH (partitioning = ARRAY['month(order_day)'])
AS
SELECT CAST(created_at AT TIME ZONE 'Africa/Lagos' AS date) AS order_day,
       country_code,
       currency,
       count(*)                    AS orders,
       sum(total_amount)           AS revenue,
       round(avg(total_amount), 2) AS avg_order_value
FROM postgres.app.orders
WHERE order_status = 'delivered'
GROUP BY 1, 2, 3;
-- CREATE TABLE: 21 rows

-- Now inspect the files and snapshots of the daily_revenue table
SELECT file_path, record_count, file_size_in_bytes
FROM lakehouse.sandbox."daily_revenue$files";

SELECT committed_at, operation,
       element_at(summary, 'added-records')   AS added_rows,
       coalesce(CAST(element_at(summary, 'deleted-records') AS bigint), 0) AS deleted_rows,
       element_at(summary, 'total-records')   AS total_rows,
       element_at(summary, 'total-data-files') AS total_files
FROM lakehouse.sandbox."daily_revenue$snapshots"
ORDER BY committed_at;

DROP TABLE lakehouse.sandbox.daily_revenue;//