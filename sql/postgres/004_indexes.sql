-- =============================================================================
-- 004_indexes.sql
-- Primary keys and UNIQUE constraints already create their own indexes, so they
-- are not repeated here. PostgreSQL does NOT index foreign keys automatically,
-- so every FK used in joins is covered below.
--
-- Indexing principles used in this file
--   * Foreign keys      : indexed so joins and parent deletes stay fast.
--   * Time-range filters: (parent_id, timestamp) composites for "this customer's
--                         / restaurant's orders, newest first".
--   * Incremental loads : updated_at is the watermark for downstream extraction.
--   * Partial indexes   : only the rows queries actually target (active
--                         deliveries, available riders), which keeps them small.
--   * No standalone indexes on low-cardinality status columns; they are rarely
--     chosen by the planner and slow every write.
-- =============================================================================


-- -----------------------------------------------------------------------------
-- customers
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_customers_location
    ON app.customers (country, state, city);
CREATE INDEX IF NOT EXISTS ix_customers_signup_at
    ON app.customers (signup_at);
CREATE INDEX IF NOT EXISTS ix_customers_updated_at
    ON app.customers (updated_at);


-- -----------------------------------------------------------------------------
-- restaurants
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_restaurants_location
    ON app.restaurants (country, state, city);
CREATE INDEX IF NOT EXISTS ix_restaurants_cuisine_type
    ON app.restaurants (cuisine_type)
    WHERE restaurant_status = 'active';
CREATE INDEX IF NOT EXISTS ix_restaurants_name_trgm
    ON app.restaurants USING gin (restaurant_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_restaurants_updated_at
    ON app.restaurants (updated_at);


-- -----------------------------------------------------------------------------
-- menu_items
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_menu_items_restaurant_category
    ON app.menu_items (restaurant_id, category);
CREATE INDEX IF NOT EXISTS ix_menu_items_name_trgm
    ON app.menu_items USING gin (item_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS ix_menu_items_updated_at
    ON app.menu_items (updated_at);


-- -----------------------------------------------------------------------------
-- riders
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_riders_location_status
    ON app.riders (state, city, rider_status);
-- Dispatch lookup: "which active riders are free in this city right now?"
CREATE INDEX IF NOT EXISTS ix_riders_dispatch
    ON app.riders (state, city)
    WHERE rider_status = 'active' AND availability_status = 'available';
CREATE INDEX IF NOT EXISTS ix_riders_updated_at
    ON app.riders (updated_at);


-- -----------------------------------------------------------------------------
-- service_charge_configs
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_service_charge_configs_effective
    ON app.service_charge_configs (effective_from, effective_to)
    WHERE is_active;


-- -----------------------------------------------------------------------------
-- orders
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_orders_customer_ordered_at
    ON app.orders (customer_id, ordered_at DESC);
CREATE INDEX IF NOT EXISTS ix_orders_restaurant_ordered_at
    ON app.orders (restaurant_id, ordered_at DESC);
CREATE INDEX IF NOT EXISTS ix_orders_status_ordered_at
    ON app.orders (order_status, ordered_at);
CREATE INDEX IF NOT EXISTS ix_orders_ordered_at
    ON app.orders (ordered_at);
CREATE INDEX IF NOT EXISTS ix_orders_service_charge_config
    ON app.orders (service_charge_config_id)
    WHERE service_charge_config_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_orders_scheduled_for
    ON app.orders (scheduled_for)
    WHERE is_scheduled;
CREATE INDEX IF NOT EXISTS ix_orders_promo_code
    ON app.orders (promo_code)
    WHERE promo_code IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_orders_updated_at
    ON app.orders (updated_at);


-- -----------------------------------------------------------------------------
-- order_items
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_order_items_order_id
    ON app.order_items (order_id);
CREATE INDEX IF NOT EXISTS ix_order_items_menu_item_id
    ON app.order_items (menu_item_id);
CREATE INDEX IF NOT EXISTS ix_order_items_updated_at
    ON app.order_items (updated_at);


-- -----------------------------------------------------------------------------
-- payments
-- order_id lookups are served by uq_payments_order_attempt (order_id, payment_attempt_number).
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_payments_status_paid_at
    ON app.payments (payment_status, paid_at);
CREATE INDEX IF NOT EXISTS ix_payments_updated_at
    ON app.payments (updated_at);

-- Integrity rule: an order can have many attempts but only one that took the money.
-- Refunded statuses are included because a successful payment later becomes 'refunded'.
CREATE UNIQUE INDEX IF NOT EXISTS uq_payments_one_paid_per_order
    ON app.payments (order_id)
    WHERE payment_status IN ('successful', 'refunded', 'partially_refunded');


-- -----------------------------------------------------------------------------
-- deliveries
-- order_id lookups are served by uq_deliveries_order_id.
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_deliveries_rider_assigned_at
    ON app.deliveries (rider_id, assigned_at DESC)
    WHERE rider_id IS NOT NULL;
-- Live operations view: deliveries still in progress.
CREATE INDEX IF NOT EXISTS ix_deliveries_in_progress
    ON app.deliveries (delivery_status)
    WHERE delivery_status IN ('pending_assignment', 'assigned', 'picked_up', 'in_transit');
CREATE INDEX IF NOT EXISTS ix_deliveries_updated_at
    ON app.deliveries (updated_at);


-- -----------------------------------------------------------------------------
-- reviews
-- order_id lookups are served by uq_reviews_order_review_type.
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_reviews_customer_id
    ON app.reviews (customer_id);
CREATE INDEX IF NOT EXISTS ix_reviews_restaurant_review_at
    ON app.reviews (restaurant_id, review_at DESC)
    WHERE restaurant_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_reviews_rider_review_at
    ON app.reviews (rider_id, review_at DESC)
    WHERE rider_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_reviews_updated_at
    ON app.reviews (updated_at);
