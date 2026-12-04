-- =============================================================================
-- 012_schema_hardening.sql
-- Schema review fixes. Additive only: earlier migrations are never edited
-- (the runner checksums them), so every correction lives here.
--
--   1. One unit for every rate: a FRACTION between 0 and 1 (0.075 = 7.5%).
--      tax_configs / restaurant_commission_configs / orders.tax_rate /
--      orders.commission_rate previously allowed 0-100 while the generator,
--      restaurants.commission_rate and service-charge rates use fractions.
--   2. Multi-country money: no silent 'NGN' default, ISO-4217 format checks,
--      order currency must be its country's currency, payments must be in the
--      order's currency. mobile_money added (M-Pesa, MTN MoMo, Airtel Money).
--   3. Geography: country_code is required and must agree with city_id.
--   4. Order integrity: full lifecycle timeline, delivered => completed_at,
--      reviews must match the order's customer / restaurant / delivery rider.
--   5. Fixes: half-filled coordinates were accepted (NULL in a CHECK passes),
--      three CHECKs in 009 were always true, countries had no updated_at
--      trigger, triggers from 008-010 were inconsistent, a duplicate index.
--   6. Table comments for the data catalog (pgAdmin, dbt docs, AI agent).
-- =============================================================================


-- =============================================================================
-- 1. RATE UNITS: fractions everywhere (0.0750 = 7.5%)
-- =============================================================================

ALTER TABLE app.tax_configs
    DROP CONSTRAINT ck_tax_configs_rate,
    ADD CONSTRAINT ck_tax_configs_rate
        CHECK (tax_rate BETWEEN 0 AND 1);

ALTER TABLE app.restaurant_commission_configs
    DROP CONSTRAINT ck_restaurant_commission_configs_rate,
    ADD CONSTRAINT ck_restaurant_commission_configs_rate
        CHECK (commission_rate BETWEEN 0 AND 1);

ALTER TABLE app.orders
    DROP CONSTRAINT ck_orders_tax_rate,
    ADD CONSTRAINT ck_orders_tax_rate
        CHECK (tax_rate IS NULL OR tax_rate BETWEEN 0 AND 1),
    DROP CONSTRAINT ck_orders_commission_rate,
    ADD CONSTRAINT ck_orders_commission_rate
        CHECK (commission_rate IS NULL OR commission_rate BETWEEN 0 AND 1);

COMMENT ON COLUMN app.tax_configs.tax_rate IS
    'Tax rate as a fraction: 0.0750 = 7.5%.';
COMMENT ON COLUMN app.restaurant_commission_configs.commission_rate IS
    'Commission rate as a fraction: 0.1500 = 15%.';
COMMENT ON COLUMN app.restaurants.commission_rate IS
    'Current commission rate as a fraction (0.1500 = 15%). Orders keep their own snapshot.';
COMMENT ON COLUMN app.service_charge_configs.percentage_rate IS
    'Service charge rate as a fraction (0.0250 = 2.5%) when charge_type = percentage.';
COMMENT ON COLUMN app.orders.tax_rate IS
    'Tax rate applied at order time, as a fraction (0.0750 = 7.5%). Snapshot of tax_configs.tax_rate.';
COMMENT ON COLUMN app.orders.commission_rate IS
    'Vendor commission rate applied at order time, as a fraction (0.1500 = 15%). Snapshot of restaurant_commission_configs.commission_rate.';


-- =============================================================================
-- 2. MONEY ACROSS MARKETS
-- =============================================================================

-- A missing currency must fail loudly, not become Nigerian naira.
ALTER TABLE app.orders                 ALTER COLUMN currency DROP DEFAULT;
ALTER TABLE app.payments               ALTER COLUMN currency DROP DEFAULT;
ALTER TABLE app.service_charge_configs ALTER COLUMN currency DROP DEFAULT;

ALTER TABLE app.orders
    ADD CONSTRAINT ck_orders_currency CHECK (currency ~ '^[A-Z]{3}$');
ALTER TABLE app.payments
    ADD CONSTRAINT ck_payments_currency CHECK (currency ~ '^[A-Z]{3}$');
ALTER TABLE app.service_charge_configs
    ADD CONSTRAINT ck_service_charge_configs_currency CHECK (currency ~ '^[A-Z]{3}$');

-- An order is priced in its country's currency (a Kenyan order is in KES).
ALTER TABLE app.countries
    ADD CONSTRAINT uq_countries_code_currency UNIQUE (country_code, default_currency);

ALTER TABLE app.orders
    ADD CONSTRAINT fk_orders_country_currency
        FOREIGN KEY (country_code, currency)
        REFERENCES app.countries (country_code, default_currency);

-- A payment is in the same currency as the order it pays for.
ALTER TABLE app.orders
    ADD CONSTRAINT uq_orders_id_currency UNIQUE (order_id, currency);

ALTER TABLE app.payments
    ADD CONSTRAINT fk_payments_order_currency
        FOREIGN KEY (order_id, currency)
        REFERENCES app.orders (order_id, currency);

-- Mobile money is the dominant digital payment method in KE, GH, UG and RW.
ALTER TABLE app.payments
    DROP CONSTRAINT chk_payments_method,
    ADD CONSTRAINT chk_payments_method
        CHECK (payment_method IN ('card', 'bank_transfer', 'mobile_money', 'wallet', 'cash'));


-- =============================================================================
-- 3. GEOGRAPHY: country is required and agrees with the city
-- =============================================================================
-- cities already has UNIQUE (city_id, country_code) for exactly this purpose.
-- Composite FKs are skipped when city_id is NULL (MATCH SIMPLE).

ALTER TABLE app.customers              ALTER COLUMN country_code SET NOT NULL;
ALTER TABLE app.restaurants            ALTER COLUMN country_code SET NOT NULL;
ALTER TABLE app.riders                 ALTER COLUMN country_code SET NOT NULL;
ALTER TABLE app.orders                 ALTER COLUMN country_code SET NOT NULL;
ALTER TABLE app.service_charge_configs ALTER COLUMN country_code SET NOT NULL;

ALTER TABLE app.customers
    ADD CONSTRAINT fk_customers_city_country
        FOREIGN KEY (city_id, country_code)
        REFERENCES app.cities (city_id, country_code);

ALTER TABLE app.restaurants
    ADD CONSTRAINT fk_restaurants_city_country
        FOREIGN KEY (city_id, country_code)
        REFERENCES app.cities (city_id, country_code);

ALTER TABLE app.riders
    ADD CONSTRAINT fk_riders_city_country
        FOREIGN KEY (city_id, country_code)
        REFERENCES app.cities (city_id, country_code);

ALTER TABLE app.orders
    ADD CONSTRAINT fk_orders_delivery_city_country
        FOREIGN KEY (delivery_city_id, country_code)
        REFERENCES app.cities (city_id, country_code);


-- =============================================================================
-- 4. ORDER INTEGRITY
-- =============================================================================

-- Every lifecycle timestamp is at or after ordered_at, a delivered order has a
-- completion time, and a cancelled order never completes.
ALTER TABLE app.orders
    ADD CONSTRAINT ck_orders_timeline
        CHECK (    (accepted_at  IS NULL OR accepted_at  >= ordered_at)
               AND (ready_at     IS NULL OR ready_at     >= ordered_at)
               AND (completed_at IS NULL OR completed_at >= ordered_at)),
    ADD CONSTRAINT ck_orders_delivered_has_completed_at
        CHECK (order_status <> 'delivered' OR completed_at IS NOT NULL),
    ADD CONSTRAINT ck_orders_cancelled_not_completed
        CHECK (cancelled_at IS NULL OR completed_at IS NULL);

-- A review belongs to the order's own customer, the order's own restaurant,
-- and the rider who actually delivered it.
ALTER TABLE app.orders
    ADD CONSTRAINT uq_orders_id_customer   UNIQUE (order_id, customer_id),
    ADD CONSTRAINT uq_orders_id_restaurant UNIQUE (order_id, restaurant_id);

ALTER TABLE app.deliveries
    ADD CONSTRAINT uq_deliveries_order_rider UNIQUE (order_id, rider_id);

ALTER TABLE app.reviews
    ADD CONSTRAINT fk_reviews_order_customer
        FOREIGN KEY (order_id, customer_id)
        REFERENCES app.orders (order_id, customer_id),
    ADD CONSTRAINT fk_reviews_order_restaurant
        FOREIGN KEY (order_id, restaurant_id)
        REFERENCES app.orders (order_id, restaurant_id),
    ADD CONSTRAINT fk_reviews_delivery_rider
        FOREIGN KEY (order_id, rider_id)
        REFERENCES app.deliveries (order_id, rider_id);


-- =============================================================================
-- 5. FIXES
-- =============================================================================

-- 5a. Half-filled coordinates. In a CHECK, NULL counts as a pass, so
--     (latitude NULL, longitude 3.4) slipped through the old rule.
ALTER TABLE app.restaurants
    DROP CONSTRAINT chk_restaurants_coordinates,
    ADD CONSTRAINT chk_restaurants_coordinates
        CHECK (    (latitude IS NULL AND longitude IS NULL)
               OR (    latitude  IS NOT NULL AND latitude  BETWEEN -90  AND 90
                   AND longitude IS NOT NULL AND longitude BETWEEN -180 AND 180));

ALTER TABLE app.orders
    DROP CONSTRAINT chk_orders_coordinates,
    ADD CONSTRAINT chk_orders_coordinates
        CHECK (    (delivery_latitude IS NULL AND delivery_longitude IS NULL)
               OR (    delivery_latitude  IS NOT NULL AND delivery_latitude  BETWEEN -90  AND 90
                   AND delivery_longitude IS NOT NULL AND delivery_longitude BETWEEN -180 AND 180));

-- 5b. Always-true checks from 009 (both branches reduce to amount >= 0, which
--     chk_orders_amounts_non_negative already enforces). The real snapshot
--     rules are ck_orders_tax_rate_snapshot / ck_orders_commission_rate_snapshot (011).
ALTER TABLE app.orders
    DROP CONSTRAINT ck_orders_tax_config_consistency,
    DROP CONSTRAINT ck_orders_delivery_fee_config_consistency,
    DROP CONSTRAINT ck_orders_commission_config_consistency;

-- 5c. Duplicate of the index behind uq_market_launches_city.
DROP INDEX app.idx_market_launches_city;

-- 5d. updated_at triggers: same name and behaviour as 005 on every table
--     (countries had none; 008-010 fired even when nothing changed).
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'countries', 'cities', 'neighborhoods', 'delivery_zones', 'market_launches',
        'tax_configs', 'delivery_fee_configs', 'restaurant_commission_configs',
        'customer_addresses'
    ]
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_%1$s_updated_at ON app.%1$I', t);
        EXECUTE format('DROP TRIGGER IF EXISTS trg_%1$s_set_updated_at ON app.%1$I', t);
        EXECUTE format(
            'CREATE TRIGGER trg_%1$s_set_updated_at
                 BEFORE UPDATE ON app.%1$I
                 FOR EACH ROW
                 WHEN (OLD.* IS DISTINCT FROM NEW.*)
                 EXECUTE FUNCTION app.set_updated_at()', t);
    END LOOP;
END
$$;


-- =============================================================================
-- 6. TABLE CATALOG
-- =============================================================================

COMMENT ON SCHEMA app IS 'Operational (OLTP) source database of the simulated food-delivery platform.';

-- Geography
COMMENT ON TABLE app.countries      IS 'Markets the platform operates in, with their default currency.';
COMMENT ON TABLE app.cities         IS 'Cities inside a country, with IANA timezone used to generate local business hours.';
COMMENT ON TABLE app.neighborhoods  IS 'Named areas inside a city where customers live and restaurants trade.';
COMMENT ON TABLE app.delivery_zones IS 'Operational dispatch areas inside a city; drive delivery pricing and rider allocation.';

-- Commercial configuration (effective-dated: new rule = new row)
COMMENT ON TABLE app.market_launches               IS 'When the platform went live in each city; nothing in a city may predate its launch.';
COMMENT ON TABLE app.tax_configs                   IS 'Effective-dated tax (VAT) rules per country.';
COMMENT ON TABLE app.delivery_fee_configs          IS 'Effective-dated delivery pricing per zone and distance band (base fee + per-km fee).';
COMMENT ON TABLE app.restaurant_commission_configs IS 'Effective-dated commission the platform takes from restaurants, per country and tier.';
COMMENT ON TABLE app.service_charge_configs        IS 'Effective-dated service charge billed to customers, per country (percentage or flat).';

-- Customers
COMMENT ON TABLE app.customers          IS 'People who order food: profile, signup channel and verification status.';
COMMENT ON TABLE app.customer_addresses IS 'Saved delivery addresses; a customer can have several (home, work, other).';

-- Supply
COMMENT ON TABLE app.restaurants IS 'Vendors that sell food: location, cuisine, tier and operating details.';
COMMENT ON TABLE app.menu_items  IS 'Dishes and drinks a restaurant sells, with current price and availability.';
COMMENT ON TABLE app.riders      IS 'Delivery riders: vehicle, home city/zone, status and live availability.';

-- Transactions
COMMENT ON TABLE app.orders      IS 'Central fact: one customer order from one restaurant, with pricing snapshot, delivery destination and lifecycle timestamps.';
COMMENT ON TABLE app.order_items IS 'Line items of an order; name and price are snapshots so history survives menu changes.';
COMMENT ON TABLE app.payments    IS 'Payment attempts for an order; failures and retries are separate rows, at most one attempt captures money.';
COMMENT ON TABLE app.deliveries  IS 'Fulfilment of an order by a rider: assignment, pickup and drop-off timestamps.';
