-- =============================================================================
-- 007_market_country_codes.sql
-- Adds country identification and country relationships.
-- =============================================================================

-- 1. CUSTOMERS
ALTER TABLE app.customers
ADD COLUMN country_code CHAR(2);

ALTER TABLE app.customers
ADD CONSTRAINT fk_customers_country
FOREIGN KEY (country_code)
REFERENCES app.countries(country_code);


-- 2. RESTAURANTS
ALTER TABLE app.restaurants
ADD COLUMN country_code CHAR(2);

ALTER TABLE app.restaurants
ADD CONSTRAINT fk_restaurants_country
FOREIGN KEY (country_code)
REFERENCES app.countries(country_code);


-- 3. RIDERS
ALTER TABLE app.riders
ADD COLUMN country_code CHAR(2);

ALTER TABLE app.riders
ADD CONSTRAINT fk_riders_country
FOREIGN KEY (country_code)
REFERENCES app.countries(country_code);


-- 4. SERVICE CHARGE CONFIGURATIONS
ALTER TABLE app.service_charge_configs
ADD COLUMN country_code CHAR(2);

ALTER TABLE app.service_charge_configs
ADD CONSTRAINT fk_service_charge_configs_country
FOREIGN KEY (country_code)
REFERENCES app.countries(country_code);


-- 5. ORDERS
ALTER TABLE app.orders
ADD COLUMN country_code CHAR(2);

ALTER TABLE app.orders
ADD CONSTRAINT fk_orders_country
FOREIGN KEY (country_code)
REFERENCES app.countries(country_code);


-- 6. INDEXES
CREATE INDEX idx_customers_country_code
    ON app.customers(country_code);

CREATE INDEX idx_restaurants_country_code
    ON app.restaurants(country_code);

CREATE INDEX idx_riders_country_code
    ON app.riders(country_code);

CREATE INDEX idx_service_charge_configs_country_code
    ON app.service_charge_configs(country_code);

CREATE INDEX idx_orders_country_code
    ON app.orders(country_code);