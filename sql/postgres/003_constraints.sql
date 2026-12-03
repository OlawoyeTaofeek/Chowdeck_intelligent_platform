-- =============================================================================
-- 003_constraints.sql
-- Foreign keys, unique constraints and check constraints.
-- Run once against the tables created by 002_schema.sql.
-- Naming: fk_<table>_<ref>, uq_<table>_<cols>, chk_<table>_<rule>
-- NOTE: the status value lists below are the contract for your data generators
--       and pipelines. Adjust them to match your real domain before loading data.
-- =============================================================================

-- customers -------------------------------------------------------------------
ALTER TABLE app.customers
    ADD CONSTRAINT uq_customers_email         UNIQUE (email),
    ADD CONSTRAINT uq_customers_phone_number  UNIQUE (phone_number),
    ADD CONSTRAINT chk_customers_email_format
        CHECK (email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    ADD CONSTRAINT chk_customers_phone_not_blank
        CHECK (length(btrim(phone_number)) > 0),
    ADD CONSTRAINT chk_customers_status
        CHECK (customer_status IN ('active', 'inactive', 'suspended')),
    ADD CONSTRAINT chk_customers_gender
        CHECK (gender IS NULL OR gender IN ('male', 'female', 'other', 'prefer_not_to_say')),
    ADD CONSTRAINT chk_customers_date_of_birth
        CHECK (date_of_birth IS NULL OR date_of_birth BETWEEN DATE '1900-01-01' AND CURRENT_DATE),
    ADD CONSTRAINT chk_customers_signup_channel
        CHECK (signup_channel IS NULL OR signup_channel IN ('ios', 'android', 'web'));

-- restaurants -----------------------------------------------------------------
ALTER TABLE app.restaurants
    ADD CONSTRAINT chk_restaurants_cuisine_type
        CHECK (cuisine_type IN (
            'nigerian', 'grills_bbq', 'fast_food', 'chinese', 'continental',
            'italian', 'indian', 'lebanese_middle_eastern', 'asian_other', 'seafood',
            'bakery_pastries', 'desserts_ice_cream', 'coffee_cafe', 'breakfast_brunch',
            'healthy_vegetarian', 'drinks_smoothies', 'other')),
    ADD CONSTRAINT chk_restaurants_restaurant_status
        CHECK (restaurant_status IN ('active', 'inactive', 'suspended')),
    ADD CONSTRAINT chk_restaurants_email_format
        CHECK (email IS NULL OR email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    ADD CONSTRAINT chk_restaurants_rating
        CHECK (rating IS NULL OR rating BETWEEN 0 AND 5),
    ADD CONSTRAINT chk_restaurants_rating_count
        CHECK (rating_count >= 0),
    ADD CONSTRAINT chk_restaurants_commission_rate
        CHECK (commission_rate BETWEEN 0 AND 1),
    ADD CONSTRAINT chk_restaurants_min_order_amount
        CHECK (min_order_amount >= 0),
    ADD CONSTRAINT chk_restaurants_coordinates
    CHECK (
        (latitude IS NULL AND longitude IS NULL)
        OR
        (
            latitude BETWEEN -90 AND 90
            AND longitude BETWEEN -180 AND 180
        )
    ),
    ADD CONSTRAINT chk_restaurants_prep_time
        CHECK (avg_prep_time_minutes IS NULL OR avg_prep_time_minutes > 0);

-- menu_items ------------------------------------------------------------------
ALTER TABLE app.menu_items
    ADD CONSTRAINT fk_menu_items_restaurant
        FOREIGN KEY (restaurant_id) REFERENCES app.restaurants (restaurant_id),
    ADD CONSTRAINT chk_menu_items_price
        CHECK (price >= 0),
    ADD CONSTRAINT chk_menu_items_prep_time
        CHECK (preparation_time_minutes IS NULL OR preparation_time_minutes > 0),
    ADD CONSTRAINT chk_menu_items_calories
        CHECK (calories IS NULL OR calories >= 0);

-- riders ----------------------------------------------------------------------
ALTER TABLE app.riders
    ADD CONSTRAINT uq_riders_phone_number UNIQUE (phone_number),
    ADD CONSTRAINT uq_riders_email
        UNIQUE (email),
    ADD CONSTRAINT chk_riders_vehicle_type
        CHECK (vehicle_type IN ('bicycle', 'motorcycle', 'car', 'van', 'on_foot')),
    ADD CONSTRAINT chk_riders_status
        CHECK (rider_status IN ('onboarding', 'active', 'inactive', 'suspended')),
    ADD CONSTRAINT chk_riders_availability
        CHECK (availability_status IN ('offline', 'available', 'on_delivery')),
    ADD CONSTRAINT chk_riders_date_of_birth
        CHECK (date_of_birth IS NULL OR date_of_birth BETWEEN DATE '1900-01-01' AND CURRENT_DATE),
    ADD CONSTRAINT chk_riders_rating
        CHECK (rating IS NULL OR rating BETWEEN 0 AND 5);

-- service_charge_configs ------------------------------------------------------
-- Delete this block (and orders.service_charge_config_id plus fk_orders_service_charge_config
-- below) if you decide not to keep the table.
ALTER TABLE app.service_charge_configs
    ADD CONSTRAINT chk_service_charge_configs_type
        CHECK (charge_type IN ('percentage', 'flat')),
    ADD CONSTRAINT chk_service_charge_configs_rate
        CHECK (percentage_rate IS NULL OR percentage_rate BETWEEN 0 AND 1),
    ADD CONSTRAINT chk_service_charge_configs_amounts
        CHECK (    (flat_amount IS NULL OR flat_amount >= 0)
               AND (min_amount  IS NULL OR min_amount  >= 0)
               AND (max_amount  IS NULL OR max_amount  >= 0)
               AND (min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount)),
    ADD CONSTRAINT chk_service_charge_configs_type_values
        CHECK (   (charge_type = 'percentage' AND percentage_rate IS NOT NULL)
               OR (charge_type = 'flat'       AND flat_amount     IS NOT NULL)),
    ADD CONSTRAINT chk_service_charge_configs_period
        CHECK (effective_to IS NULL OR effective_to > effective_from);


-- orders ----------------------------------------------------------------------
ALTER TABLE app.orders
    ADD CONSTRAINT uq_orders_order_reference UNIQUE (order_reference),
    ADD CONSTRAINT fk_orders_customer
        FOREIGN KEY (customer_id) REFERENCES app.customers (customer_id),
    ADD CONSTRAINT fk_orders_restaurant
        FOREIGN KEY (restaurant_id) REFERENCES app.restaurants (restaurant_id),
    ADD CONSTRAINT fk_orders_service_charge_config
        FOREIGN KEY (service_charge_config_id)
        REFERENCES app.service_charge_configs (service_charge_config_id),
    ADD CONSTRAINT chk_orders_status
        CHECK (order_status IN ('pending', 'accepted', 'preparing', 'ready_for_pickup',
                                'out_for_delivery', 'delivered', 'cancelled', 'refunded')),
    ADD CONSTRAINT chk_orders_channel
        CHECK (order_channel IS NULL OR order_channel IN ('ios', 'android', 'web')),
    ADD CONSTRAINT chk_orders_scheduled
        CHECK (is_scheduled = (scheduled_for IS NOT NULL)),
    ADD CONSTRAINT chk_orders_scheduled_for_after_order
        CHECK (scheduled_for IS NULL OR scheduled_for >= ordered_at),
    ADD CONSTRAINT chk_orders_amounts_non_negative
        CHECK (    subtotal >= 0
               AND delivery_fee >= 0
               AND service_charge >= 0
               AND vat_amount >= 0
               AND discount_amount >= 0
               AND vendor_commission_amount >= 0),
    ADD CONSTRAINT chk_orders_service_charge_rate
        CHECK (service_charge_rate IS NULL OR service_charge_rate BETWEEN 0 AND 1),
    ADD CONSTRAINT chk_orders_total_amount
        CHECK (total_amount = subtotal + delivery_fee + service_charge + vat_amount - discount_amount
               AND total_amount >= 0),
    ADD CONSTRAINT chk_orders_ready
    CHECK (
        ready_at IS NULL
        OR accepted_at IS NULL
        OR ready_at >= accepted_at
    ),
    ADD CONSTRAINT chk_orders_completed
    CHECK (
        completed_at IS NULL
        OR ready_at IS NULL
        OR completed_at >= ready_at
    ),
    ADD CONSTRAINT chk_orders_cancellation
        CHECK ((order_status = 'cancelled') = (cancelled_at IS NOT NULL)),
    ADD CONSTRAINT chk_orders_cancelled
    CHECK (
        cancelled_at IS NULL OR cancelled_at >= ordered_at
    ),
    ADD CONSTRAINT chk_orders_cancelled_by
        CHECK (cancelled_by IS NULL
               OR cancelled_by IN ('customer', 'restaurant', 'rider', 'system', 'support')),
    ADD CONSTRAINT chk_orders_coordinates
    CHECK (
        (delivery_latitude IS NULL AND delivery_longitude IS NULL)
        OR
        (
            delivery_latitude BETWEEN -90 AND 90
            AND delivery_longitude BETWEEN -180 AND 180
        )
    );

-- order_items -----------------------------------------------------------------
ALTER TABLE app.order_items
    ADD CONSTRAINT fk_order_items_order
        FOREIGN KEY (order_id) REFERENCES app.orders (order_id),
    ADD CONSTRAINT fk_order_items_menu_item
        FOREIGN KEY (menu_item_id) REFERENCES app.menu_items (menu_item_id),
    ADD CONSTRAINT chk_order_items_quantity
        CHECK (quantity > 0),
    ADD CONSTRAINT chk_order_items_unit_price
        CHECK (unit_price >= 0),
    ADD CONSTRAINT chk_order_items_subtotal
        CHECK (subtotal = quantity * unit_price),
    ADD CONSTRAINT chk_order_items_discount_amount
        CHECK (discount_amount >= 0 AND discount_amount <= subtotal),
    ADD CONSTRAINT chk_order_items_total_amount
        CHECK (total_amount = subtotal - discount_amount);

-- payments --------------------------------------------------------------------
ALTER TABLE app.payments
    ADD CONSTRAINT uq_payments_transaction_ref UNIQUE (transaction_ref),
    ADD CONSTRAINT uq_payments_order_attempt   UNIQUE (order_id, payment_attempt_number),
    ADD CONSTRAINT fk_payments_order
        FOREIGN KEY (order_id) REFERENCES app.orders (order_id),
    ADD CONSTRAINT chk_payments_attempt_number
        CHECK (payment_attempt_number > 0),
    ADD CONSTRAINT chk_payments_method
        CHECK (payment_method IN ('card', 'bank_transfer', 'wallet', 'cash')),
    ADD CONSTRAINT chk_payments_status
        CHECK (payment_status IN ('pending', 'successful', 'failed',
                                  'refunded', 'partially_refunded')),
    ADD CONSTRAINT chk_payments_amount
        CHECK (amount >= 0),
    ADD CONSTRAINT chk_payments_refunded_amount
        CHECK (refunded_amount >= 0 AND refunded_amount <= amount),
    ADD CONSTRAINT chk_payments_paid_at
        CHECK (payment_status NOT IN ('successful', 'refunded', 'partially_refunded')
               OR paid_at IS NOT NULL),

    -- Refund fields must agree with the payment status.
    ADD CONSTRAINT chk_payments_refund_consistency
        CHECK (   (payment_status = 'refunded'           AND refunded_amount = amount)
               OR (payment_status = 'partially_refunded' AND refunded_amount > 0 AND refunded_amount < amount)
               OR (payment_status NOT IN ('refunded', 'partially_refunded') AND refunded_amount = 0)),
    ADD CONSTRAINT chk_payments_refunded_at
        CHECK ((refunded_amount > 0) = (refunded_at IS NOT NULL)),
    ADD CONSTRAINT chk_payments_failure_reason
        CHECK (failure_reason IS NULL OR payment_status = 'failed');

-- deliveries ------------------------------------------------------------------
ALTER TABLE app.deliveries
    ADD CONSTRAINT uq_deliveries_order_id UNIQUE (order_id),
    ADD CONSTRAINT fk_deliveries_order
        FOREIGN KEY (order_id) REFERENCES app.orders (order_id),
    ADD CONSTRAINT fk_deliveries_rider
        FOREIGN KEY (rider_id) REFERENCES app.riders (rider_id),
    ADD CONSTRAINT chk_deliveries_status
        CHECK (delivery_status IN ('pending_assignment', 'assigned', 'picked_up',
                                   'in_transit', 'delivered', 'failed', 'cancelled')),
    ADD CONSTRAINT chk_deliveries_distance
        CHECK (distance_km IS NULL OR distance_km >= 0),

    -- Timestamps follow the delivery sequence:
    -- assigned -> arrived at pickup -> picked up -> delivered.
    ADD CONSTRAINT chk_deliveries_timeline
        CHECK (    (assigned_at IS NULL OR arrived_at_pickup_at IS NULL OR arrived_at_pickup_at >= assigned_at)
               AND (arrived_at_pickup_at IS NULL OR pickup_at IS NULL OR pickup_at >= arrived_at_pickup_at)
               AND (assigned_at IS NULL OR pickup_at IS NULL OR pickup_at >= assigned_at)
               AND (pickup_at IS NULL OR delivered_at IS NULL OR delivered_at >= pickup_at)),

    -- Status and data must agree.
    ADD CONSTRAINT chk_deliveries_assigned_has_rider
        CHECK (delivery_status NOT IN ('assigned', 'picked_up', 'in_transit', 'delivered')
               OR (rider_id IS NOT NULL AND assigned_at IS NOT NULL)),
    ADD CONSTRAINT chk_deliveries_picked_up_has_pickup_at
        CHECK (delivery_status NOT IN ('picked_up', 'in_transit', 'delivered')
               OR pickup_at IS NOT NULL),
    ADD CONSTRAINT chk_deliveries_delivered_at
        CHECK ((delivery_status = 'delivered') = (delivered_at IS NOT NULL)),
    ADD CONSTRAINT chk_deliveries_failure_reason
        CHECK (failure_reason IS NULL OR delivery_status = 'failed');

-- reviews ---------------------------------------------------------------------
ALTER TABLE app.reviews
    ADD CONSTRAINT uq_reviews_order_review_type UNIQUE (order_id, review_type),  -- one review per target per order
    ADD CONSTRAINT fk_reviews_order
        FOREIGN KEY (order_id) REFERENCES app.orders (order_id),
    ADD CONSTRAINT fk_reviews_customer
        FOREIGN KEY (customer_id) REFERENCES app.customers (customer_id),
    ADD CONSTRAINT fk_reviews_restaurant
        FOREIGN KEY (restaurant_id) REFERENCES app.restaurants (restaurant_id),
    ADD CONSTRAINT fk_reviews_rider
        FOREIGN KEY (rider_id) REFERENCES app.riders (rider_id),
    ADD CONSTRAINT chk_reviews_review_type
        CHECK (review_type IN ('restaurant', 'rider')),
    ADD CONSTRAINT chk_reviews_rating
        CHECK (rating BETWEEN 1 AND 5),
    -- Exactly the target that matches review_type must be set.
    ADD CONSTRAINT chk_reviews_target_matches_type
        CHECK (    (review_type = 'restaurant') = (restaurant_id IS NOT NULL)
               AND (review_type = 'rider')      = (rider_id IS NOT NULL));