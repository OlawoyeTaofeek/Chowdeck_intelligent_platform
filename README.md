# Chowdeck Intelligence Platform

A production-style **Data Engineering and Analytics Engineering platform** built around a realistic food-delivery business.

The project is designed to simulate how a modern data platform could ingest, validate, process, model, analyze, and serve data from a food-delivery application at increasing scale.

The platform starts as a fully reproducible **local environment** and progressively evolves toward cloud-native architectures using technologies such as **AWS, Snowflake, Databricks, Kafka, Debezium, Spark, dbt, Airflow, and AI agents**.

> **All data in this project is synthetic.** Restaurant branches carry the names of real brands
> (Chicken Republic, KFC, Java House, Nando's, ...) to make the data feel familiar, but every
> order, price, rating and review attached to them is randomly generated. Nothing here reflects
> the real performance, menus or customers of any business. This project is not affiliated
> with Chowdeck or any of the brands named.

---

## Table of Contents

- [1. Project Overview](#1-project-overview)
- [2. Why This Project Exists](#2-why-this-project-exists)
- [3. Business Domain](#3-business-domain)
- [4. What We Are Building](#4-what-we-are-building)
- [5. Architecture Evolution](#5-architecture-evolution)
- [6. Data Lifecycle](#6-data-lifecycle)
- [7. Data Generation Strategy](#7-data-generation-strategy)
- [8. Data Realism](#8-data-realism)
- [9. Source Data Model](#9-source-data-model)
- [10. How the Tables Are Connected](#10-how-the-tables-are-connected)
- [11. Core Entity Relationships](#11-core-entity-relationships)
- [12. Reference Data](#12-reference-data)
- [13. Customer Data](#13-customer-data)
- [14. Restaurant and Menu Data](#14-restaurant-and-menu-data)
- [15. Order Lifecycle](#15-order-lifecycle)
- [16. Payment and Delivery Lifecycle](#16-payment-and-delivery-lifecycle)
- [17. Reviews](#17-reviews)
- [18. Data Generation Pipeline](#18-data-generation-pipeline)
- [19. Incremental Generation](#19-incremental-generation)
- [20. Idempotency and Resumability](#20-idempotency-and-resumability)
- [21. Data Quality Problems](#21-data-quality-problems)
- [22. Data Ingestion](#22-data-ingestion)
- [23. MinIO Data Lake](#23-minio-data-lake)
- [24. Spark Processing](#24-spark-processing)
- [25. Bronze, Silver and Gold](#25-bronze-silver-and-gold)
- [26. DuckDB Analytical Warehouse](#26-duckdb-analytical-warehouse)
- [27. dbt Transformation Layer](#27-dbt-transformation-layer)
- [28. Airflow Orchestration](#28-airflow-orchestration)
- [29. Data Quality and Validation](#29-data-quality-and-validation)
- [30. Data Lineage and Observability](#30-data-lineage-and-observability)
- [31. Metabase Analytics](#31-metabase-analytics)
- [32. AI Analytics Agent](#32-ai-analytics-agent)
- [33. Streaming Architecture](#33-streaming-architecture)
- [34. CDC Architecture](#34-cdc-architecture)
- [35. Cloud Evolution](#35-cloud-evolution)
- [36. Snowflake Architecture](#36-snowflake-architecture)
- [37. AWS Architecture](#37-aws-architecture)
- [38. Databricks Architecture](#38-databricks-architecture)
- [39. GCP Architecture](#39-gcp-architecture)
- [40. Repository Structure](#40-repository-structure)
- [41. Development Philosophy](#41-development-philosophy)
- [42. Engineering Principles](#42-engineering-principles)
- [43. Project Roadmap](#43-project-roadmap)

---

# 1. Project Overview

The **Chowdeck Intelligence Platform** is a simulated production data platform for a food-delivery company.

It models the complete journey of operational data:

```text
Operational Application
        │
        ▼
    PostgreSQL
        │
        │ Batch / CDC
        ▼
   Data Ingestion
        │
        ▼
      MinIO
   Data Lake / Object Storage
        │
        ▼
      Spark
   Processing Layer
        │
        ├───────────────┐
        ▼               ▼
     Bronze          Silver
        │               │
        └───────┬───────┘
                ▼
              Gold
                │
                ▼
             DuckDB
                │
                ▼
              dbt
                │
                ▼
        Analytical Models
                │
        ┌───────┴────────┐
        ▼                ▼
    Metabase        AI Agent Layer
        │                │
        ▼                ▼
    Dashboards      Text-to-SQL
                         │
                         ▼
                     SQL Query
                         │
                         ▼
                    Warehouse
                         │
                         ▼
                    Chart + Insight
```

The architecture is intentionally built **brick by brick** rather than starting with a complex cloud architecture.

---

# 2. Why This Project Exists

This project is designed to demonstrate practical Data Engineering and Analytics Engineering skills.

The goal is not simply to create a collection of Docker containers.

The goal is to demonstrate the ability to design a complete data platform capable of handling:

- large datasets
- incremental ingestion
- batch processing
- streaming data
- CDC
- schema evolution
- duplicate events
- late-arriving data
- out-of-order events
- bad records
- data quality validation
- idempotent processing
- orchestration
- transformation
- analytics
- lineage
- observability
- warehouse modeling
- AI-assisted analytics

The platform should progressively move from:

```text
Small local system
        ↓
Production-style local system
        ↓
Large-scale local simulation
        ↓
Streaming system
        ↓
Cloud architecture
        ↓
AI-powered analytical platform
```

---

# 3. Business Domain

The simulated company is **Chowdeck**, a food-delivery platform.

The platform connects:

```text
Customers
    │
    ▼
Restaurants
    │
    ▼
Menu Items
    │
    ▼
Orders
    │
    ├── Order Items
    ├── Payments
    └── Deliveries
            │
            ▼
          Riders
```

Customers can:

- register
- maintain addresses
- browse restaurants
- order food
- make payments
- receive deliveries
- review restaurants
- potentially review riders

Restaurants can:

- operate in cities
- offer menu items
- receive orders
- prepare orders
- receive commissions

Riders can:

- accept deliveries
- pick up orders
- deliver orders
- receive ratings

---

# 4. What We Are Building

The platform has several major layers.

## Layer 1 — Operational Source

PostgreSQL represents the transactional application database.

```text
PostgreSQL
├── customers
├── customer_addresses
├── restaurants
├── menu_items
├── riders
├── orders
├── order_items
├── payments
├── deliveries
├── reviews
└── reference/configuration tables
```

---

## Layer 2 — Data Generation

A deterministic Python data-generation system creates realistic synthetic operational data.

It is designed to eventually generate:

- thousands of customers
- thousands of restaurants
- tens of thousands of menu items
- millions of orders
- tens/hundreds of millions of order items
- millions of payments
- millions of deliveries
- millions of reviews

The generator supports multiple profiles.

```text
SMALL
  ↓
DEV
  ↓
FULL
  ↓
STRESS
```

This allows development with small datasets while preserving the same generation logic used at larger scales.

---

## Layer 3 — Ingestion

Data is extracted from PostgreSQL and delivered into object storage.

Primary technologies include:

- Python
- dlt
- MinIO

Later:

- Debezium
- Kafka

---

## Layer 4 — Data Lake

MinIO acts as the local S3-compatible object store.

Conceptually:

```text
MinIO
│
├── raw/
├── bronze/
├── silver/
└── gold/
```

The lake becomes the central historical storage layer.

---

## Layer 5 — Processing

Apache Spark processes larger datasets.

Spark is responsible for tasks such as:

- parsing
- cleaning
- standardization
- deduplication
- joins
- enrichment
- aggregations
- incremental processing

---

## Layer 6 — Analytical Warehouse

DuckDB is used as the initial local analytical warehouse.

Later this architecture is reproduced with:

- Snowflake
- Databricks
- cloud data warehouses

---

## Layer 7 — Analytics Engineering

dbt provides:

- transformations
- testing
- documentation
- lineage
- analytical models
- business logic

---

## Layer 8 — BI

Metabase provides dashboards and analytical exploration.

---

## Layer 9 — AI Analytics

An AI agent eventually sits above the warehouse.

The user can ask:

> "What was our average order value in Lagos during the last six months?"

The system should:

```text
Natural Language
        ↓
LLM
        ↓
Business Context
        ↓
Text-to-SQL
        ↓
SQL Validation
        ↓
Warehouse
        ↓
Query Result
        ↓
Chart
        ↓
Insight Explanation
```

---

# 5. Architecture Evolution

The project intentionally evolves through several architectures.

## Stage 1 — Local Batch Platform

```text
PostgreSQL
    ↓
dlt
    ↓
MinIO
    ↓
Spark
    ↓
DuckDB
    ↓
dbt
    ↓
Metabase
```

---

## Stage 2 — Production-Style Local Platform

Additional infrastructure:

```text
PostgreSQL
pgAdmin
dlt
MinIO
Spark
DuckDB
dbt
Airflow
Great Expectations
Data Lineage
Metabase
```

---

## Stage 3 — CDC / Streaming

```text
PostgreSQL
    ↓
Debezium
    ↓
Kafka
    ↓
MinIO / Streaming Consumers
    ↓
Spark Structured Streaming
    ↓
Bronze
    ↓
Silver
    ↓
Gold
```

---

## Stage 4 — Cloud

The same conceptual platform is reproduced using cloud services.

Examples:

```text
AWS
Snowflake
Databricks
GCP
```

The objective is to understand the architecture rather than become dependent on a single vendor.

---

# 6. Data Lifecycle

Every important record follows a lifecycle.

For example, an order:

```text
Application
    ↓
PostgreSQL
    ↓
Extracted
    ↓
Raw Object
    ↓
Bronze
    ↓
Validated / Cleaned
    ↓
Silver
    ↓
Business Transformation
    ↓
Gold
    ↓
Warehouse
    ↓
dbt
    ↓
Analytics
```

The same principle applies to:

- customers
- restaurants
- menu items
- payments
- deliveries
- reviews

---

# 7. Data Generation Strategy

The synthetic data generator is not intended to create random nonsense.

It is intended to create **business-consistent synthetic data**.

The generator therefore follows relationships between entities.

For example:

```text
Country
   ↓
City
   ↓
Neighborhood
   ↓
Delivery Zone
   ↓
Restaurant
   ↓
Menu Item
```

and:

```text
Customer
   ↓
Customer Address
   ↓
Order
   ↓
Order Item
   ↓
Payment
   ↓
Delivery
   ↓
Review
```

---

# 8. Data Realism

The generated data should exhibit realistic business patterns.

Examples include:

### Geographic realism

Customers should belong to real supported markets.

```text
Nigeria
 ├── Lagos
 ├── Abuja
 └── Ibadan

Ghana
 ├── Accra
 └── Kumasi

Kenya
 └── Nairobi

South Africa
 ├── Johannesburg
 └── Cape Town

Rwanda
 └── Kigali

Uganda
 └── Kampala
```

---

### Temporal realism

Data is generated within a configurable simulation period.

Current simulation period:

```text
2023-01-01
      ↓
2026-11-30
```

Timestamps use UTC-aware datetimes.

---

### Customer realism

Customer generation considers:

- age distribution
- gender
- country
- city
- neighborhood
- signup channel
- signup date
- customer status
- verification status

---

### Order realism

Orders should have coherent lifecycle timestamps.

For example:

```text
created
   ↓
confirmed
   ↓
preparing
   ↓
ready_for_pickup
   ↓
picked_up
   ↓
out_for_delivery
   ↓
delivered
```

Cancelled orders follow appropriate alternative paths.

---

# 9. Source Data Model

The source model consists of several categories.

## Geography

```text
countries
cities
neighborhoods
delivery_zones
```

---

## Commercial Configuration

```text
market_launches
tax_configs
delivery_fee_configs
restaurant_commission_configs
service_charge_configs
```

---

## Customers

```text
customers
customer_addresses
```

---

## Supply

```text
restaurants
menu_items
riders
```

---

## Transactions

```text
orders
order_items
payments
deliveries
```

---

## Feedback

```text
reviews
```

---

# 10. How the Tables Are Connected

The overall relationship is:

```text
COUNTRIES
    │
    ├───────────────┐
    ▼               ▼
  CITIES       MARKET_LAUNCHES
    │
    ▼
NEIGHBORHOODS
    │
    ▼
DELIVERY_ZONES
    │
    ├───────────────┐
    ▼               ▼
CUSTOMERS        RESTAURANTS
    │               │
    ▼               ▼
CUSTOMER_       MENU_ITEMS
ADDRESSES           │
                    │
                    └──────────┐
                               ▼
                            ORDERS
                               │
                         ┌─────┴─────┐
                         ▼           ▼
                    ORDER_ITEMS   PAYMENTS
                         │
                         │
                         ▼
                     DELIVERIES
                         │
                         ▼
                       RIDERS

ORDERS ───────────────► REVIEWS
RESTAURANTS ──────────► REVIEWS
RIDERS ───────────────► REVIEWS
```

---

# 11. Core Entity Relationships

## Country → City

One country can contain multiple cities.

```text
country
   │
   ├── Lagos
   ├── Abuja
   └── Ibadan
```

Relationship:

```text
countries 1 ──────── * cities
```

---

## City → Neighborhood

```text
cities 1 ──────── * neighborhoods
```

---

## Neighborhood → Delivery Zone

A delivery zone belongs to a geographic market/city area.

```text
neighborhood
      ↓
delivery_zone
```

---

## Customer → Address

A customer can have multiple addresses.

```text
customer
   │
   ├── home
   ├── work
   └── other
```

Relationship:

```text
customers 1 ──────── * customer_addresses
```

One address can be marked as the default address.

---

# 12. Reference Data

Reference data defines the environment in which transactional data exists.

Examples:

```text
countries
cities
neighborhoods
delivery_zones
market_launches
tax_configs
delivery_fee_configs
restaurant_commission_configs
service_charge_configs
```

Reference data should generally be generated before transactional entities.

The dependency flow is:

```text
countries
   ↓
cities
   ↓
neighborhoods
   ↓
delivery_zones
   ↓
commercial configurations
```

This prevents downstream records from inventing invalid geographic or business relationships.

---

# 13. Customer Data

Customers are generated after reference data.

```text
reference_data
      ↓
customers
      ↓
customer_addresses
```

Customer attributes include:

- customer ID
- name
- email
- phone
- gender
- date of birth
- country
- country code
- city
- city ID
- neighborhood ID
- signup channel
- signup timestamp
- customer status
- verification status

The generator uses deterministic seeds so that the same configuration produces reproducible data.

---

# 14. Restaurant and Menu Data

Restaurants are associated with geography.

```text
country
   ↓
city
   ↓
neighborhood / delivery zone
   ↓
restaurant
```

Restaurants then provide menu items.

```text
restaurant
     │
     ├── menu item
     ├── menu item
     └── menu item
```

Relationship:

```text
restaurants 1 ──────── * menu_items
```

A restaurant may have many menu items.

Menu items should contain realistic:

- names
- descriptions
- categories
- prices
- currencies
- availability
- creation timestamps
- update timestamps

---

# 15. Order Lifecycle

Orders are the central transactional entity.

An order connects:

```text
Customer
   +
Restaurant
   +
Address
   +
Order Items
   +
Payment
   +
Delivery
```

Conceptually:

```text
CUSTOMER
    │
    ▼
  ORDER
    │
    ├──────────────► RESTAURANT
    │
    ├──────────────► CUSTOMER_ADDRESS
    │
    ├──────────────► ORDER_ITEMS
    │                      │
    │                      ▼
    │                 MENU_ITEMS
    │
    ├──────────────► PAYMENTS
    │
    └──────────────► DELIVERY
                           │
                           ▼
                         RIDER
```

---

# 16. Payment and Delivery Lifecycle

## Payment

An order can have payment attempts.

```text
order
  │
  ├── payment attempt 1
  ├── payment attempt 2
  └── successful payment
```

This allows the platform to model:

- failed payment
- retry
- successful payment
- multiple payment attempts

---

## Delivery

A delivery connects:

```text
Order
  ↓
Rider
```

Delivery status can progress through states such as:

```text
assigned
   ↓
accepted
   ↓
picked_up
   ↓
out_for_delivery
   ↓
delivered
```

The generator intentionally supports imperfect events later.

For example:

```text
PICKED_UP
   ↓
OUT_FOR_DELIVERY
   ↓
DELIVERED
```

but a bad event stream may contain:

```text
DELIVERED
   ↓
PICKED_UP
```

This will allow the downstream pipeline to demonstrate event ordering and state correction.

---

# 17. Reviews

Reviews can be associated with completed customer experiences.

A review may target:

```text
Restaurant
```

or:

```text
Rider
```

This allows analytical questions such as:

- Which restaurants have the highest ratings?
- Which riders receive the best ratings?
- Does delivery time affect ratings?
- Do repeat customers leave higher/lower ratings?

---

# 18. Data Generation Pipeline

Generation is intentionally dependency-aware.

The general sequence is:

```text
config.py
    ↓
state.py
    ↓
reference_data.py
    ↓
customers.py
    ↓
customer_addresses.py
    ↓
restaurants.py
    ↓
menu_items.py
    ↓
riders.py
    ↓
orders.py
    ↓
order_items.py
    ↓
payments.py
    ↓
deliveries.py
    ↓
reviews.py
```

This ordering is important.

For example, an order cannot be generated correctly until:

```text
customer exists
restaurant exists
menu items exist
customer address exists
```

Likewise, a delivery cannot be generated correctly until:

```text
order exists
rider exists
```

---

# 19. Incremental Generation

The generator is designed to simulate data arriving over time rather than creating one enormous static dataset.

For example:

```text
Day 1
  10,000 customers
  500 restaurants
  5,000 orders

Day 2
  + customers
  + restaurants
  + orders

Day 3
  + customers
  + orders
  + payments
  + deliveries
```

This allows the ingestion system to experience realistic incremental loads.

---

# 20. Idempotency and Resumability

The generator maintains state.

The state tracks information such as:

```text
next_ids
generated_counts
completed_batches
completed_steps
last_batch_ids
checkpoints
simulation_time
```

The objective is that a process can stop and continue without regenerating previously committed data.

Example:

```text
Expected customers = 10,000

Generated:
    4,000

Process crashes

Restart

Remaining:
    6,000
```

The generator should continue from the correct state rather than blindly generating another 10,000.

---

## ID Allocation

IDs are reserved through the generation state.

IDs are never intentionally reused.

If a process crashes after reserving an ID, a small ID gap may exist.

That is acceptable.

The system prioritizes:

```text
ID uniqueness
+
resumability
+
correctness
```

over perfectly contiguous IDs.

---

# 21. Data Quality Problems

The platform intentionally introduces bad data later in the pipeline.

Examples include:

### Negative monetary values

```text
order_total = -500
```

---

### Invalid country

```text
country_code = XX
```

---

### Missing foreign key

```text
restaurant_id = NULL
```

---

### Invalid timestamp

```text
delivered_at < created_at
```

---

### Duplicate event

The same order event appears twice.

```text
event_id = 12345
event_id = 12345
```

---

### Late-arriving event

An event from yesterday arrives today.

```text
event_time = yesterday
ingestion_time = today
```

---

### Out-of-order event

```text
DELIVERED
PICKED_UP
OUT_FOR_DELIVERY
```

---

### Schema evolution

A new column appears:

```text
delivery_instructions
```

The pipeline must handle the schema change without unnecessarily breaking historical processing.

---

# 22. Data Ingestion

The first ingestion architecture is batch-oriented.

```text
PostgreSQL
     ↓
dlt
     ↓
MinIO
```

The ingestion layer must eventually support:

- incremental extraction
- checkpoints
- retries
- deduplication
- schema handling
- validation
- metadata
- ingestion timestamps

The system should distinguish between:

```text
event time
```

and:

```text
ingestion time
```

This becomes critical when handling late-arriving data.

---

# 23. MinIO Data Lake

MinIO provides S3-compatible object storage locally.

Conceptually:

```text
data lake
│
├── raw
│
├── bronze
│
├── silver
│
└── gold
```

Raw data should preserve what was received from the source as much as practical.

Processing layers progressively improve usability and reliability.

---

# 24. Spark Processing

Spark is introduced when datasets become large enough to justify distributed-style processing.

Spark will handle:

- large-scale transformations
- joins
- deduplication
- partitioning
- aggregations
- incremental processing
- event processing
- streaming

The objective is not simply to use Spark because it is popular.

The project should demonstrate **why** Spark becomes useful.

---

# 25. Bronze, Silver and Gold

## Bronze

Bronze represents data close to ingestion.

```text
PostgreSQL
    ↓
dlt
    ↓
Bronze
```

Bronze should retain source-level information needed for replay and investigation.

Typical metadata:

```text
_ingested_at
_source
_batch_id
_record_hash
```

---

## Silver

Silver contains cleaned and standardized data.

Examples:

- normalized timestamps
- validated foreign keys
- deduplicated records
- standardized status values
- corrected data types

```text
Bronze
   ↓
Silver
```

---

## Gold

Gold contains business-ready analytical datasets.

Examples:

```text
daily_orders
customer_order_summary
restaurant_performance
delivery_performance
payment_metrics
customer_lifetime_value
```

```text
Silver
   ↓
Gold
```

---

# 26. DuckDB Analytical Warehouse

DuckDB is the initial local analytical warehouse.

The warehouse contains schemas such as:

```text
raw
staging
marts
```

Conceptually:

```text
MinIO
   ↓
Spark
   ↓
DuckDB
   ↓
dbt
```

DuckDB allows the project to develop analytical workflows locally without requiring an expensive cloud warehouse.

---

# 27. dbt Transformation Layer

dbt owns analytical transformations and business logic.

A typical dbt architecture:

```text
sources
   ↓
staging
   ↓
intermediate
   ↓
marts
```

Example:

```text
stg_orders
stg_order_items
stg_payments
stg_deliveries
       ↓
int_order_financials
int_order_delivery_metrics
       ↓
fct_orders
fct_deliveries
dim_customers
dim_restaurants
dim_menu_items
```

dbt is responsible for:

- SQL transformations
- testing
- documentation
- lineage
- incremental models
- business definitions

---

# 28. Airflow Orchestration

Airflow coordinates the data platform.

A simplified DAG:

```text
extract
   ↓
validate_source
   ↓
load_raw
   ↓
spark_bronze
   ↓
spark_silver
   ↓
dbt_staging
   ↓
dbt_marts
   ↓
data_quality
   ↓
publish
```

Airflow should eventually handle:

- scheduling
- retries
- dependencies
- backfills
- monitoring
- failure handling

---

# 29. Data Quality and Validation

Data quality exists at multiple layers.

## Source validation

Check:

- required fields
- foreign keys
- valid amounts
- valid dates
- valid countries
- valid statuses

---

## Ingestion validation

Check:

- row counts
- duplicate records
- schema changes
- missing batches
- ingestion completeness

---

## Warehouse validation

Check:

- uniqueness
- relationships
- accepted values
- non-null constraints
- business rules

Great Expectations can be used for explicit data-quality expectations.

---

# 30. Data Lineage and Observability

The platform should answer:

> Where did this analytical number come from?

For example:

```text
Metabase Metric
      ↓
dbt Model
      ↓
Silver Table
      ↓
Bronze Table
      ↓
MinIO Object
      ↓
PostgreSQL
```

Lineage allows us to trace analytical results back toward the source.

Observability should eventually cover:

- pipeline duration
- row counts
- failures
- freshness
- schema changes
- data quality
- duplicate rates
- late-arriving records

---

# 31. Metabase Analytics

Metabase provides the business-facing analytical layer.

Potential dashboards:

### Executive Dashboard

- total orders
- revenue
- average order value
- active customers
- completed deliveries
- cancellation rate

### Customer Dashboard

- new customers
- retention
- repeat order rate
- customer lifetime value
- churn

### Restaurant Dashboard

- orders per restaurant
- revenue
- average order value
- restaurant rating
- cancellation rate

### Delivery Dashboard

- average delivery time
- pickup time
- rider performance
- late deliveries
- delivery success rate

### Financial Dashboard

- gross order value
- fees
- commissions
- payment success rate
- refunds
- net revenue

---

# 32. AI Analytics Agent

The final analytical experience adds an AI layer.

A user could ask:

> "Which cities had the fastest growth in order volume during 2026?"

The agent performs:

```text
User Question
      ↓
Intent Understanding
      ↓
Semantic / Business Context
      ↓
Text-to-SQL
      ↓
SQL Validation
      ↓
Warehouse Query
      ↓
Result
      ↓
Visualization
      ↓
Explanation
```

The agent should not directly invent answers.

The warehouse remains the source of truth.

---

## Example

User:

> "What was the average delivery time in Lagos last month?"

Agent:

```text
Question
   ↓
Generate SQL
   ↓
Validate SQL
   ↓
Execute against warehouse
   ↓
Return result
   ↓
Create chart
   ↓
Explain trend
```

The eventual system should support:

- natural-language questions
- SQL generation
- SQL validation
- query execution
- chart generation
- insight generation
- follow-up questions

---

# 33. Streaming Architecture

Once batch processing is established, the project introduces streaming.

```text
PostgreSQL
      ↓
Debezium
      ↓
Kafka
      ↓
Consumers
      ↓
Spark Structured Streaming
      ↓
Bronze
      ↓
Silver
      ↓
Gold
```

Streaming introduces new engineering challenges:

- duplicate events
- ordering
- offsets
- replay
- late data
- watermarks
- checkpointing
- exactly-once / effectively-once processing
- schema evolution

---

# 34. CDC Architecture

Debezium captures database changes.

For example:

```text
PostgreSQL orders

UPDATE orders
SET status = 'delivered'
WHERE order_id = 123;
```

CDC produces an event representing that change.

Conceptually:

```text
PostgreSQL
     │
     ▼
WAL
     │
     ▼
Debezium
     │
     ▼
Kafka
     │
     ▼
Order Change Event
```

This allows downstream systems to react to changes rather than repeatedly extracting entire tables.

---

# 35. Cloud Evolution

The local architecture becomes the blueprint for cloud implementations.

The conceptual architecture remains:

```text
Operational Source
        ↓
Ingestion / CDC
        ↓
Object Storage
        ↓
Processing
        ↓
Warehouse
        ↓
Transformation
        ↓
BI / AI
```

Only the infrastructure changes.

This demonstrates that the engineer understands the underlying architecture rather than simply knowing a specific vendor product.

---

# 36. Snowflake Architecture

A future Snowflake implementation can follow:

```text
PostgreSQL
     ↓
CDC / Batch
     ↓
S3
     ↓
Snowflake
     ↓
dbt
     ↓
BI
```

Snowflake concepts to demonstrate:

- databases
- schemas
- warehouses
- stages
- file formats
- COPY INTO
- Snowpipe
- streams
- tasks
- clustering
- time travel
- roles
- RBAC
- cost management

---

# 37. AWS Architecture

The AWS version may use:

```text
PostgreSQL
      ↓
DMS / Debezium / CDC
      ↓
S3
      ↓
Glue / EMR / Spark
      ↓
Athena / Redshift / Snowflake
      ↓
dbt
      ↓
BI
```

Other AWS services may be introduced where appropriate:

- IAM
- VPC
- S3
- CloudWatch
- Secrets Manager
- ECS
- EKS
- Lambda
- Glue
- MSK
- RDS

The exact service should be selected based on architectural requirements rather than simply adding services for the sake of complexity.

---

# 38. Databricks Architecture

The Databricks version focuses on the lakehouse model.

```text
PostgreSQL
     ↓
CDC
     ↓
S3
     ↓
Databricks
     ↓
Delta Lake
     ↓
Bronze
     ↓
Silver
     ↓
Gold
     ↓
BI / AI
```

This provides experience with:

- Delta Lake
- Spark
- notebooks
- jobs
- workflows
- Unity Catalog
- data governance
- lakehouse architecture

---

# 39. GCP Architecture

A GCP implementation can follow the same principles.

For example:

```text
PostgreSQL
     ↓
Cloud Storage
     ↓
Dataflow / Dataproc
     ↓
BigQuery
     ↓
dbt
     ↓
BI / AI
```

The goal is to understand how the same data-platform principles map onto different cloud ecosystems.

---

# 40. Repository Structure

The repository is organized around clear responsibilities.

A simplified structure:

```text
chowdeck_intelligent_platform/
│
├── README.md
├── pyproject.toml
├── uv.lock
├── .env.example
├── .gitignore
│
├── docker/
│   ├── postgres/
│   ├── pgadmin/
│   ├── minio/
│   └── ...
│
├── src/
│   └── chowdeck_intelligent_platform/
│       │
│       ├── config/
│       │
│       ├── db/
│       │   ├── migrations/
│       │   └── ...
│       │
│       ├── data_generation/
│       │   ├── config.py
│       │   ├── state.py
│       │   ├── reference_data.py
│       │   ├── customers.py
│       │   ├── customer_addresses.py
│       │   ├── restaurants.py
│       │   ├── menu_items.py
│       │   ├── riders.py
│       │   ├── orders.py
│       │   ├── order_items.py
│       │   ├── payments.py
│       │   ├── deliveries.py
│       │   └── reviews.py
│       │
│       ├── ingestion/
│       │   └── ...
│       │
│       ├── validation/
│       │   └── ...
│       │
│       └── ...
│
├── data/
│   ├── generated/
│   ├── warehouse/
│   └── ...
│
├── minio/
│   └── ...
│
├── spark/
│   └── ...
│
├── dbt/
│   └── ...
│
├── airflow/
│   └── ...
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── data_quality/
│
└── docs/
    ├── architecture/
    ├── data_model/
    ├── pipelines/
    └── cloud/
```

The exact structure will evolve as new components are introduced.

---

# 41. Development Philosophy

The project follows a **brick-by-brick engineering approach**.

We do not introduce every technology simultaneously.

Instead:

```text
Understand
    ↓
Build
    ↓
Validate
    ↓
Scale
    ↓
Introduce complexity
    ↓
Validate again
```

For example:

```text
PostgreSQL
    ↓
Generate realistic data
    ↓
Validate source
    ↓
Ingest batch data
    ↓
Add MinIO
    ↓
Add Spark
    ↓
Add DuckDB
    ↓
Add dbt
    ↓
Add Airflow
    ↓
Add data quality
    ↓
Add lineage
    ↓
Add Kafka
    ↓
Add Debezium
    ↓
Add streaming
    ↓
Move to cloud
    ↓
Add AI analytics
```

This prevents the project from becoming a collection of disconnected technologies.

---

# 42. Engineering Principles

The platform follows several important principles.

## 1. Correctness before scale

A correct 10,000-row pipeline is more valuable than a broken 100-million-row pipeline.

---

## 2. Deterministic generation

The same configuration and seed should produce reproducible synthetic data.

---

## 3. Referential integrity

Generated entities must respect relationships.

For example:

```text
order.customer_id
```

must refer to an existing customer.

---

## 4. Incremental processing

The platform should not assume that all data arrives at once.

---

## 5. Idempotency

Running a pipeline twice should not unintentionally double the data.

---

## 6. Replayability

Raw data should be preserved sufficiently to allow downstream processing to be replayed.

---

## 7. Data quality

Bad data is expected and should be handled deliberately.

---

## 8. Observability

A pipeline that cannot explain what happened is difficult to operate.

---

## 9. Separation of concerns

Each layer has a responsibility.

```text
PostgreSQL
    = operational source

dlt
    = ingestion

MinIO
    = object storage

Spark
    = large-scale processing

DuckDB / Snowflake
    = analytical warehouse

dbt
    = analytical transformation

Airflow
    = orchestration

Great Expectations
    = data quality

Metabase
    = BI

AI Agent
    = natural-language analytical interface
```

---

# 43. Project Roadmap

## Phase 1 — Business and Data Model

- [x] Define business requirements
- [x] Design source data model
- [x] Define relationships
- [x] Define realistic markets
- [x] Define transactional lifecycle
- [x] Define data quality scenarios

---

## Phase 2 — PostgreSQL

- [x] Docker PostgreSQL
- [x] pgAdmin
- [x] Database migrations
- [x] Extensions
- [x] Tables
- [x] Constraints
- [x] Indexes
- [x] Triggers
- [ ] Source-data validation
- [ ] PostgreSQL benchmarking

---

## Phase 3 — Data Generation

- [x] Generation configuration
- [x] Generation state
- [x] Reference data
- [x] Customers
- [x] Customer addresses
- [ ] Restaurants
- [ ] Menu items
- [ ] Riders
- [ ] Orders
- [ ] Order items
- [ ] Payments
- [ ] Deliveries
- [ ] Reviews
- [ ] Generator integration
- [ ] Small dataset validation
- [ ] Large dataset generation
- [ ] Performance benchmarking

---

## Phase 4 — Batch Ingestion

- [ ] Python ingestion framework
- [ ] dlt
- [ ] Incremental extraction
- [ ] Checkpointing
- [ ] Idempotency
- [ ] MinIO
- [ ] Raw data layout
- [ ] Ingestion metadata
- [ ] Retry handling

---

## Phase 5 — Processing

- [ ] Spark setup
- [ ] Bronze layer
- [ ] Silver layer
- [ ] Gold layer
- [ ] Deduplication
- [ ] Late-arriving data
- [ ] Schema evolution
- [ ] Bad-record handling

---

## Phase 6 — Analytical Warehouse

- [ ] DuckDB integration
- [ ] Raw schema
- [ ] Staging schema
- [ ] Marts schema
- [ ] Incremental loading
- [ ] Warehouse validation

---

## Phase 7 — dbt

- [ ] dbt project
- [ ] Sources
- [ ] Staging models
- [ ] Intermediate models
- [ ] Fact models
- [ ] Dimension models
- [ ] Tests
- [ ] Documentation
- [ ] Lineage

---

## Phase 8 — Orchestration

- [ ] Airflow
- [ ] DAGs
- [ ] Scheduling
- [ ] Retries
- [ ] Backfills
- [ ] Dependency management
- [ ] Monitoring

---

## Phase 9 — Data Quality

- [ ] Great Expectations
- [ ] Source validation
- [ ] Ingestion validation
- [ ] Transformation validation
- [ ] Business-rule validation
- [ ] Data-quality reporting

---

## Phase 10 — Analytics

- [ ] Metabase
- [ ] Executive dashboard
- [ ] Customer analytics
- [ ] Restaurant analytics
- [ ] Delivery analytics
- [ ] Financial analytics
- [ ] Operational analytics

---

## Phase 11 — Streaming

- [ ] Kafka
- [ ] Topics
- [ ] Producers
- [ ] Consumers
- [ ] Debezium
- [ ] PostgreSQL CDC
- [ ] Event ordering
- [ ] Duplicate events
- [ ] Late events
- [ ] Schema evolution
- [ ] Spark Structured Streaming

---

## Phase 12 — Cloud

### AWS

- [ ] S3
- [ ] IAM
- [ ] RDS
- [ ] Glue / Spark
- [ ] Kafka/MSK
- [ ] CloudWatch
- [ ] Warehouse integration

### Snowflake

- [ ] Database
- [ ] Schemas
- [ ] Warehouses
- [ ] Stages
- [ ] Loading
- [ ] Streams
- [ ] Tasks
- [ ] RBAC
- [ ] dbt

### Databricks

- [ ] Workspace
- [ ] Spark
- [ ] Delta Lake
- [ ] Bronze
- [ ] Silver
- [ ] Gold
- [ ] Unity Catalog
- [ ] Workflows

### GCP

- [ ] Cloud Storage
- [ ] BigQuery
- [ ] Data processing
- [ ] IAM
- [ ] Orchestration

---

## Phase 13 — AI Analytics

- [ ] Natural-language interface
- [ ] Semantic layer
- [ ] Text-to-SQL
- [ ] SQL validation
- [ ] Warehouse execution
- [ ] Chart generation
- [ ] Insight generation
- [ ] Conversational follow-up
- [ ] Query observability
- [ ] AI safety / query controls

---

# Final Architecture

The eventual platform should look conceptually like this:

```text
                         ┌─────────────────────┐
                         │      Users          │
                         └──────────┬──────────┘
                                    │
                    ┌───────────────┴────────────────┐
                    │                                │
                    ▼                                ▼
              ┌──────────┐                    ┌───────────┐
              │ Metabase │                    │ AI Agent  │
              └────┬─────┘                    └─────┬─────┘
                   │                                │
                   │                                ▼
                   │                         Text-to-SQL
                   │                                │
                   └──────────────┬─────────────────┘
                                  ▼
                         ┌─────────────────┐
                         │ Analytical      │
                         │ Warehouse       │
                         │                 │
                         │ DuckDB/Snowflake│
                         │ /BigQuery       │
                         └────────┬────────┘
                                  │
                                dbt
                                  │
                                  ▼
                         ┌─────────────────┐
                         │ Gold / Marts    │
                         └────────┬────────┘
                                  │
                                  ▼
                         ┌─────────────────┐
                         │ Silver          │
                         └────────┬────────┘
                                  │
                                  ▼
                         ┌─────────────────┐
                         │ Bronze          │
                         └────────┬────────┘
                                  │
                                  ▼
                         ┌─────────────────┐
                         │ MinIO / S3      │
                         └────────┬────────┘
                                  │
                    ┌─────────────┴─────────────┐
                    │                           │
                 Batch                        CDC
                    │                           │
                  dlt                    Debezium + Kafka
                    │                           │
                    └─────────────┬─────────────┘
                                  ▼
                         ┌─────────────────┐
                         │   PostgreSQL    │
                         │                 │
                         │ Operational DB  │
                         └─────────────────┘
                                  ▲
                                  │
                         ┌─────────────────┐
                         │ Data Generator  │
                         │                 │
                         │ Synthetic Data  │
                         └─────────────────┘
```

The important idea is that this project is not simply a collection of tools.

It is one evolving data platform.

The same business data moves through increasingly sophisticated architectures:

```text
Synthetic OLTP Data
        ↓
PostgreSQL
        ↓
Batch Ingestion
        ↓
Object Storage
        ↓
Distributed Processing
        ↓
Lakehouse Layers
        ↓
Analytical Warehouse
        ↓
Analytics Engineering
        ↓
BI
        ↓
Streaming / CDC
        ↓
Cloud
        ↓
AI-powered Analytics
```

The final goal is to demonstrate the ability to design and build a **reliable, scalable, observable, analytical data platform from source system to end-user experience**.