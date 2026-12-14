# Data Model: KPIs, Gold Star Schema and ML Datasets

How the gold layer is modelled so that it answers the questions a food-delivery business like
Chowdeck actually asks, and serves machine learning without leakage. Every KPI below is computable
from columns that exist in the source today; gaps are listed explicitly.

> Status date: 2026-12-14. Design document: gold and the ML layer are **planned** (bronze is
> built, see [architecture.md](architecture.md)). Built with dbt; portable to Snowflake and AWS
> (section 7).

---

## 1. Design rules

1. **Grain first.** Every table states what one row is. No table mixes grains.
2. **One definition per metric.** GMV, net revenue, delivery time and active customer are defined
   once (section 2) and reused; dashboards never re-derive them.
3. **History is kept where the business changes.** Prices, commission tiers, restaurant status and
   customer location are SCD Type 2; facts point at the version that was true at order time.
4. **Money in two currencies.** Every amount is kept in local currency (`*_local`) and converted to
   a reporting currency (`*_usd`) at the order date's rate, so Lagos and Nairobi can be compared.
5. **ML tables are point-in-time.** A feature row only uses data known *before* its `as_of` time,
   and labels only use data *after* it. No leakage.
6. **Engine-neutral SQL.** dbt cross-database macros, no engine-specific functions in models, so the
   same project runs on Trino locally and Snowflake or Athena in the cloud.

---

## 2. KPI catalog

Status values used below come from the source CHECK constraints: orders `pending, accepted,
preparing, ready_for_pickup, out_for_delivery, delivered, cancelled, refunded`; deliveries
`pending_assignment, assigned, picked_up, in_transit, delivered, failed, cancelled`; payments
`pending, successful, failed, refunded, partially_refunded`.

### 2.1 Growth and customers

| KPI | Definition | Source |
|---|---|---|
| Orders | Count of orders placed (`ordered_at`), and of **completed** orders (`order_status = 'delivered'`) | orders |
| GMV | Sum of `total_amount` of completed orders (what customers paid: food, fees, tax, less discounts) | orders |
| Food sales | Sum of `subtotal` of completed orders | orders |
| AOV | GMV / completed orders | orders |
| Active customers (DAU / WAU / MAU) | Distinct customers with ≥ 1 completed order in the day / week / month | orders |
| New customers | Customers whose **first** completed order falls in the period | fct_orders.is_first_order |
| Order frequency | Completed orders / active customers per month | orders |
| Repeat rate | Share of active customers with ≥ 2 completed orders in the period | orders |
| Days between orders | `ordered_at - previous ordered_at` per customer; report median and p75 | fct_orders.days_since_previous_order |
| Time to second order | Days from first to second completed order: the strongest early retention signal | fct_orders |
| Cohort retention | % of a first-order-month cohort active in month 1, 2, 3, ... | fct_customer_monthly |
| Growth accounting | Each month: new + retained + resurrected − churned = active. **Quick ratio** = (new + resurrected) / churned | fct_customer_monthly |
| Signup → first order conversion | Share of signups with a completed order within 7 / 30 days, by `signup_channel` | customers, orders |
| LTV (observed) | Cumulative net revenue per customer by cohort month and age | fct_orders |

### 2.2 Unit economics (platform view)

| KPI | Definition | Source |
|---|---|---|
| Commission revenue | Sum of `vendor_commission_amount` | orders |
| Fee revenue | Sum of `delivery_fee` + `service_charge` | orders |
| Discounts | Sum of `discount_amount` (orders and items); discount rate = discounts / food sales | orders, order_items |
| Net revenue | Commission + fees − discounts | orders |
| Take rate | Net revenue / GMV | orders |
| Promo usage | Share of orders with `promo_code`, revenue per promo | orders |
| Refund rate | Refunded amount / successful amount | payments |
| Tax collected | Sum of `vat_amount`, by country and `tax_config` version | orders |

*Gap:* rider payouts and payment-processing costs are not in the source, so **contribution margin**
cannot be computed yet. Planned: a synthetic `rider_payouts` source, or an assumed cost per delivery
documented as an assumption.

### 2.3 Delivery and operations

| KPI | Definition | Source |
|---|---|---|
| Delivery time | `delivered_at - ordered_at`, p50 / p90 per city, zone, hour | orders, deliveries |
| Prep time | `ready_at - accepted_at` per restaurant | orders |
| Restaurant acceptance time | `accepted_at - ordered_at` | orders |
| Rider assignment time | `assigned_at - ready_at` (or `- accepted_at`) | deliveries |
| Pickup wait | `pickup_at - arrived_at_pickup_at` (rider waiting at the restaurant) | deliveries |
| Last-mile time | `delivered_at - pickup_at`, and per km using `distance_km` | deliveries |
| ETA accuracy | `delivered_at - estimated_delivery_at`; **on-time rate** = share delivered ≤ ETA (+ tolerance) | deliveries |
| Cancellation rate | Cancelled / placed, split by `cancelled_by` (customer, restaurant, rider, system, support) and `cancellation_reason` | orders |
| Failed deliveries | `delivery_status = 'failed'`, by `failure_reason` | deliveries |
| Scheduled orders | Share and punctuality of `is_scheduled` orders vs `scheduled_for` | orders |

### 2.4 Payments

| KPI | Definition | Source |
|---|---|---|
| Payment success rate | Successful attempts / attempts, by method and provider | payments |
| First-attempt success | Orders paid on `payment_attempt_number = 1` | payments |
| Retries per order | Average attempts per paid order | payments |
| Failure reasons | Distribution of `failure_reason` | payments |
| Payment mix | Share of card / bank transfer / mobile money / wallet / cash, per country | payments |

### 2.5 Supply: restaurants and riders

| KPI | Definition | Source |
|---|---|---|
| Active restaurants | Restaurants with ≥ 1 completed order in the period; also share `accepting_orders` | orders, restaurants |
| Restaurant GMV concentration | Share of GMV from the top 10% of restaurants | fct_orders |
| Brand vs independent | GMV, AOV and ratings of brand branches vs local kitchens | dim_restaurant.is_brand |
| Restaurant cancellation rate | Orders cancelled by the restaurant / orders received | orders |
| Active riders | Riders with ≥ 1 delivery in the period | deliveries |
| Rider utilisation | Deliveries per active rider per day; deliveries per rider-hour (hours approximated from first to last delivery of the day) | deliveries |
| Supply-demand ratio | Orders per active rider and per active restaurant, per zone and hour | fct_daily_zone |

### 2.6 Quality and marketplace health

| KPI | Definition | Source |
|---|---|---|
| Restaurant / rider rating | Average `rating` by `review_type`; share of 1–2 star reviews | reviews |
| Review rate | Reviews / completed orders | reviews |
| Rating vs delivery time | Rating by delivery-time bucket (does lateness drive bad reviews?) | reviews, fct_orders |
| Market launch ramp | Days from `launch_date` to 100 / 1,000 orders per day per city | market_launches, fct_daily_city |

---

## 3. Gold star schema

```mermaid
erDiagram
    dim_date ||--o{ fct_orders : ordered_on
    dim_customer ||--o{ fct_orders : "placed by (version at order time)"
    dim_restaurant ||--o{ fct_orders : "from (version at order time)"
    dim_geography ||--o{ fct_orders : "delivered to"
    fct_orders ||--o{ fct_order_items : contains
    dim_menu_item ||--o{ fct_order_items : "item (version at order time)"
    fct_orders ||--o{ fct_payments : "paid by"
    fct_orders ||--o| fct_deliveries : "delivered by"
    dim_rider ||--o{ fct_deliveries : rider
    fct_orders ||--o{ fct_reviews : reviewed
```

### 3.1 Dimensions

| Table | Grain | Type | Key columns |
|---|---|---|---|
| `dim_date` | one calendar day | static | date, day of week, week, month, quarter, is_weekend, local public holidays per country |
| `dim_geography` | one neighborhood | Type 1 | neighborhood → delivery zone → city → country, timezone, currency, city launch date |
| `dim_customer` | one **version** of a customer | **SCD2** | `customer_sk`, `customer_id`, city, neighborhood, status, signup channel, age band, `valid_from`, `valid_to`, `is_current`; PII hashed |
| `dim_restaurant` | one version of a restaurant | **SCD2** | `restaurant_sk`, brand, `is_brand`, cuisine, tier, status, commission rate, rating band, zone |
| `dim_menu_item` | one version of a menu item | **SCD2** | `menu_item_sk`, restaurant, category, **price**, availability |
| `dim_rider` | one version of a rider | **SCD2** | `rider_sk`, vehicle type, status, zone; PII hashed |
| `dim_currency` + `fx_rates` | one currency / one currency-day | reference | rate to USD per day (seeded, synthetic but plausible; documented as such) |

**SCD2 build:** dbt snapshots (`strategy: timestamp`, `updated_at`) on silver; `menu_items` is
first built by hand as a Spark MERGE in silver, to show the mechanics.
**The source's own history** (tax, delivery-fee, commission and service-charge configs already
carry `effective_from` / `effective_to`) is used directly with point-in-time joins.

### 3.2 Facts

| Table | Grain | Type | Measures and notable columns |
|---|---|---|---|
| `fct_orders` | one order | **accumulating snapshot** (row updated as milestones arrive) | amounts (`*_local`, `*_usd`), all milestone timestamps and durations (acceptance, prep, assignment, pickup wait, last mile, total, vs ETA), status, cancelled_by, `customer_order_number`, `days_since_previous_order`, `is_first_order`, `is_repeat_order`, order hour, payment method of the successful attempt, keys to dimension *versions* |
| `fct_order_items` | one order line | transaction | quantity, unit price, discount, total; joins `dim_menu_item` version at order time (price history) |
| `fct_payments` | one payment attempt | transaction | amount, refunded amount, method, provider, status, attempt number, failure reason |
| `fct_deliveries` | one delivery | transaction | rider, distance, milestone timestamps, status, failure reason |
| `fct_reviews` | one review | transaction | rating, type (restaurant / rider), review text length, sentiment (later, from the ML layer) |
| `fct_customer_monthly` | customer × month | periodic snapshot | orders, GMV, net revenue, **growth state** (new / retained / resurrected / churned), cohort month, months since first order |
| `fct_daily_city` | city × day | periodic snapshot | orders, GMV, active customers, new customers, active restaurants and riders, p50 / p90 delivery time, cancellation rate |
| `fct_daily_zone_hour` | zone × day × hour | periodic snapshot | orders, active riders, supply-demand ratio, delivery time (peak-hour planning) |
| `fct_restaurant_daily` | restaurant × day | periodic snapshot | orders, GMV, cancellations, prep time p50, rating |
| `fct_rider_daily` | rider × day | periodic snapshot | deliveries, distance, first and last delivery time, on-time rate |

**Why an accumulating snapshot for orders:** an order moves through milestones over minutes to
hours, and the business asks "where do orders get stuck?". One row per order with every milestone
makes those questions a simple `SELECT`; it is the textbook Kimball pattern for pipelines and
fulfilment processes.

**Incremental build:** facts are dbt `incremental` models (`merge` on the business key) that only
reprocess rows changed since the last run, with a lookback window for late-arriving data.

---

## 4. ML datasets

ML tables live in their own schema (`ml`), stored as Iceberg tables like everything else, so any
engine or training job can read them.

### 4.1 Point-in-time correctness

```
              as_of (snapshot time)
history ─────────────┼──────────────► future
features: only data  │  labels: only data
known before as_of   │  in (as_of, as_of + horizon]
```

A model trained on features that "saw the future" looks great offline and fails in production.
Every feature table is keyed by `(entity_id, as_of_date)`, built from data with timestamps
`< as_of_date`; every label is computed from the window after it. Train / validation / test splits
are **by time**, never random.

### 4.2 Feature tables

| Table | Key | Example features |
|---|---|---|
| `ml.customer_features_daily` | customer_id, as_of_date | recency (days since last order), frequency (orders last 7 / 30 / 90 days), monetary (GMV last 30 / 90 days), avg and trend of days between orders, tenure, cancellation rate, payment-failure count, share of orders with promo, preferred cuisine, avg rating given, city |
| `ml.restaurant_features_daily` | restaurant_id, as_of_date | orders last 7 / 30 days, prep time p50 / p90 last 30 days, restaurant cancellation rate, rating, tier, is_brand, menu size, avg price |
| `ml.rider_features_daily` | rider_id, as_of_date | deliveries last 7 / 30 days, avg speed per km, on-time rate, rating, tenure, vehicle type |
| `ml.zone_hour_features` | zone_id, date, hour | orders same hour last week, active riders, supply-demand ratio |

### 4.3 Training sets (features + label)

| Table | One row per | Label | Use |
|---|---|---|---|
| `ml.train_delivery_eta` | delivered order | actual minutes `delivered_at - ordered_at` | ETA shown to customers; features known **at order time**: distance, zone, hour, day of week, restaurant prep-time features, zone supply-demand, scheduled flag |
| `ml.train_customer_churn` | customer × snapshot date | no completed order in the next 30 days | retention campaigns; features from `customer_features_daily` at that date |
| `ml.train_order_cancellation` | order | order cancelled | flag risky orders early (new customer, payment retries, busy restaurant) |
| `ml.train_payment_failure` | payment attempt | attempt failed | route to the best provider / method |
| `ml.review_text` | review | rating (weak sentiment label) | sentiment model, RAG over customer feedback |

### 4.4 Predictions and monitoring

| Table | Contents |
|---|---|
| `ml.predictions_eta`, `ml.predictions_churn`, ... | entity, prediction, `model_name`, `model_version`, `scored_at` |
| `ml.model_metrics` | model version, dataset window, offline metrics (MAE for ETA, AUC for churn) |
| `ml.feature_drift` | feature, window, distribution statistics vs training window |

Predictions are written back to the lakehouse, so gold and dashboards can join them
(e.g. "churn risk by city"), and the AI agents can query them through the MCP server.

---

## 5. Layer responsibilities

| Layer | Tables | Built by |
|---|---|---|
| bronze | 19 source tables, latest version per key | Spark (built) |
| silver | cleaned source tables, PII hashed, quarantine tables, `menu_items` SCD2 by hand | Spark |
| gold | dimensions, facts, snapshots above | dbt |
| ml | feature, training, prediction and monitoring tables | dbt (features) + Python (training, scoring) |

---

## 6. Known gaps in the source (and the plan)

| Gap | Impact | Plan |
|---|---|---|
| No rider payouts or processing costs | No contribution margin | Add a synthetic payouts source, or a documented cost assumption |
| No FX rates | Cross-market comparisons | Seeded `fx_rates` (synthetic, documented) |
| No app events (sessions, menu views, add-to-cart) | No conversion funnel before the order | Synthetic event stream later, through Kafka (streaming phase) |
| No rider online / offline log | Utilisation approximated from deliveries | Rider status events in the streaming phase |
| No weather or traffic | ETA features limited | Out of scope; mention as a real-world feature |
| Hard deletes not captured | Deleted rows linger in bronze | CDC with Debezium |

---

## 7. Cloud portability (S3, Glue, Snowflake)

The same design runs in the cloud; only configuration and the dbt adapter change.

| Local | AWS / Snowflake | What changes |
|---|---|---|
| MinIO | **Amazon S3** | Endpoint and credentials (same S3 API) |
| Polaris (Iceberg REST catalog) | **AWS Glue Data Catalog** (Iceberg REST endpoint) or **Snowflake Open Catalog** (managed Polaris) | Catalog URI and auth in Spark / Trino config |
| Spark standalone + Spark Connect | **AWS Glue ETL jobs** (Spark) or EMR | Job packaging; the bronze and silver code stays |
| Trino | **Amazon Athena** (Trino-based) | dbt adapter `dbt-athena`, or query Iceberg via Snowflake |
| dbt on Trino | **dbt on Snowflake** (`dbt-snowflake`) | Target profile; models use cross-database macros |
| Postgres in Docker | **Amazon RDS for PostgreSQL** | Connection string |
| dlt | dlt (same code) to S3 | Bucket URL |
| Airflow (planned) | **Amazon MWAA** | DAG deployment |
| Kafka + Debezium (planned) | **Amazon MSK** + Debezium / MSK Connect | Broker endpoints |

**Snowflake reads the same Iceberg tables**: through a catalog integration with Glue or Open Catalog
(Snowflake as a reader of externally managed Iceberg), or with Snowflake-managed Iceberg tables
stored in your own S3. Either way the data stays in open format in S3; Snowflake adds compute.

**Rules that keep it portable:** Iceberg as the interchange format; partition transforms Iceberg
defines (`months`, `days`, `bucket`), which Spark, Athena and Snowflake understand; no Postgres-only
types past ingestion (e.g. TIME → text, ADR 006); decimals within precision 38; lower snake_case
names; dbt cross-database macros (`dbt.datediff`, `dbt.date_trunc`) instead of engine-specific
functions; all endpoints and credentials from environment variables.
