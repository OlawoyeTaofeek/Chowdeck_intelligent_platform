# Chowdeck Intelligence Platform
## Realistic Multi-Country Data Generation & Database Design Specification

**Status:** Proposed engineering baseline  
**Scope:** Operational PostgreSQL database and synthetic data-generation architecture  
**Initial markets:** Nigeria, Kenya, Ghana, Uganda and Tanzania  
**Objective:** Generate reproducible, realistic, large-scale food-delivery data suitable for data engineering, analytics engineering, business intelligence, machine learning and AI analytics.

---

## 1. Design objectives

The platform must simulate a growing African food-delivery business rather than generate independent random records.

The generated data must represent:

- Multi-country business operations.
- Different currencies, tax rules and payment ecosystems.
- Staggered market launches and uneven growth.
- Realistic city, neighbourhood and delivery-zone geography.
- Time-dependent customer demand.
- Customer acquisition, repeat behaviour and churn.
- Restaurant popularity and operational differences.
- Rider availability, shifts and delivery capacity.
- Payment attempts, failures, retries and refunds.
- Promotions, discounts and changing business configurations.
- Linked operational outcomes and customer satisfaction.
- Historical business events and configuration changes.
- Controlled data-quality problems in ingestion layers.

## 2. Architectural principles

1. Market-aware: behaviour and configuration vary by country and city.
2. Geography-aware: customers, restaurants and riders operate within meaningful locations.
3. Time-aware: timestamps are generated using local business time and stored in UTC.
4. Behaviour-driven: customers and restaurants have persistent behavioural profiles.
5. Event-driven: outcomes depend probabilistically on preceding events.
6. Historically consistent: historical transactions preserve the configurations used when they occurred.
7. Reproducible: generation is controlled by seeds and versioned configuration.
8. Auditable: generation assumptions and run metadata are recorded.
9. Scalable: generation uses bounded-memory batches.
10. Quality-controlled: operational records remain valid; intentional defects are isolated.

## 3. Database design extensions

### 3.1 Geography and market structure

Proposed entities:

- currencies
- country_currencies
- markets
- cities
- neighborhoods
- delivery_zones
- restaurant_delivery_zones
- rider_delivery_zones

Required relationships:

Country → Market/City → Neighborhood → Delivery Zone.

Customers, restaurants, riders and order delivery destinations should be linked to the appropriate geographic entities.

Timezone should be associated with the relevant city or market using IANA timezone identifiers.

### 3.2 Financial configuration

Proposed entities:

- tax_configs
- delivery_fee_configs
- delivery_fee_bands
- restaurant_commission_configs

Existing service_charge_configs should be reviewed and extended.

Financial configurations must support effective_from and effective_to, market/country scope, currency and active status.

Historical orders must preserve the applied tax rate, tax amount, delivery-fee configuration, delivery fee, service charge and commission values.

### 3.3 Payments

Extend payment methods to support mobile_money.

Proposed entities:

- payment_providers
- country_payment_providers

Payment records must preserve payment method, provider, attempt number, provider reference, status, amount, failure reason and refund information.

Retries must be represented as separate payment attempts.

### 3.4 Restaurant operations

Proposed entities:

- restaurant_operating_hours
- restaurant_closures
- restaurant_tiers
- restaurant_status_history

Restaurant preparation times should be influenced by cuisine, restaurant characteristics, order size and demand.

### 3.5 Rider operations

Proposed entities:

- rider_shifts
- rider_zone_assignments
- rider_status_history
- delivery_events

Delivery events must preserve the chronological transitions of a delivery.

### 3.6 Promotions

Proposed entities:

- promotion_campaigns
- promotions
- promotion_redemptions

Support percentage discounts, fixed discounts, free delivery, eligibility, minimum order amounts, redemption limits and effective periods.

### 3.7 External business context

Proposed entities:

- public_holidays
- weather_observations

These provide temporal and operational context for demand and delivery behaviour. Simulated observations must be labelled as synthetic.

## 4. Data-generation configuration

The generator will use versioned YAML configuration and validated Python models.

Configuration domains:

- Market definitions and launch dates.
- Country and currency settings.
- Tax and financial assumptions.
- Geography and delivery zones.
- Demand curves.
- Customer behavioural segments.
- Restaurant popularity and cuisine distributions.
- Rider capacity and shifts.
- Payment method/provider distributions.
- Promotions and campaign schedules.
- Weather and holiday effects.
- Failure and retry probabilities.
- Dataset profiles and batch sizes.
- Random seeds and reproducibility metadata.

Business rules must not be hardcoded throughout generator modules.

## 5. Behavioural generation rules

### Customers
- Weighted acquisition by market and time.
- Different order-frequency segments.
- Repeat-order probabilities.
- Customer lifecycle and churn.
- Country-appropriate names and phone formats.
- Realistic customer location distributions.

### Restaurants
- Uneven restaurant popularity.
- Market-specific cuisine distributions.
- Restaurant tiers and commission differences.
- Opening schedules and temporary closures.
- Cuisine- and demand-dependent preparation times.

### Orders
- Lunch and dinner demand peaks.
- Weekend and month-end variations.
- Market-specific growth patterns.
- Local-time demand converted to UTC.
- Realistic basket-size and item-count distributions.
- Financial calculations based on effective configurations.

### Payments
- Country-specific payment method distributions.
- Provider-specific success and failure probabilities.
- Separate payment attempts.
- Retry and refund behaviour.

### Deliveries
- Distance-dependent delivery fees.
- Rider assignment based on zone and availability.
- Rider shifts and capacity.
- Realistic delivery stage timestamps.
- Peak-demand and weather effects.

### Reviews
- Only eligible completed orders.
- Minority review participation.
- Mostly positive but non-uniform ratings.
- Lower ratings more likely after poor experiences.
- Separate restaurant and rider review relationships.

### Linked outcomes
- Long preparation time can increase delivery delay.
- Long delivery delay can increase cancellation and refund probabilities.
- Delivery failures can increase refund probability.
- Poor experiences can reduce repeat-order probability.
- These relationships must be probabilistic, not deterministic.

## 6. Controlled data quality

Operational PostgreSQL data must satisfy its database constraints and business rules.

Intentional defects belong in raw ingestion/test data, including:

- Duplicate records.
- Near-duplicate customers.
- Malformed phone numbers.
- Missing optional values.
- Late-arriving records.
- Out-of-order events.
- Invalid references.
- Schema evolution cases.

Every injected defect must be tracked and measurable.

## 7. Generation lifecycle

1. Load and validate generation configuration.
2. Load reference data and geography.
3. Establish market launch and growth timelines.
4. Generate customers, restaurants, riders and configurations.
5. Generate menu items.
6. Generate orders.
7. Generate order items.
8. Generate payment attempts and deliveries.
9. Generate delivery events and reviews.
10. Validate records and cross-table relationships.
11. Persist in batches.
12. Record generation-run metadata and reconciliation results.

Generation must support full historical and incremental modes.

## 8. Reproducibility and observability

Each generation run should record:

- Run ID.
- Profile.
- Random seed.
- Configuration version or checksum.
- Start and end timestamps.
- Record counts per entity.
- Batch counts.
- Validation failures.
- Persistence failures.
- Generation duration.
- Reconciliation results.

## 9. Implementation sequence

1. Review the existing PostgreSQL schema and constraints.
2. Finalize the target relational model and relationships.
3. Implement new immutable SQL migrations.
4. Update Python models to match the schema.
5. Update validation rules.
6. Build market and geography reference data.
7. Build behavioural and demand configuration.
8. Build entity generators.
9. Build event and transaction generators.
10. Build batch persistence and incremental generation.
11. Validate SMALL profile.
12. Scale to DEVELOPMENT, FULL and STRESS profiles.

## 10. Acceptance criteria

The design is accepted when:

- All generated operational records satisfy database constraints.
- Market and currency relationships are consistent.
- Financial calculations reconcile.
- Historical configurations are respected.
- Delivery geography and distance are coherent.
- Customer and restaurant distributions are non-uniform.
- Time-series patterns reflect local business time.
- Payment retries and delivery transitions are consistent.
- Linked outcomes are statistically plausible.
- Repeated seeded runs are reproducible.
- Generation operates in bounded-memory batches.
- Intentional data defects are isolated from operational records.
