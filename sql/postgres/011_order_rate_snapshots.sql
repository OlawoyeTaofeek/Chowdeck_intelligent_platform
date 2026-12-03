-- =============================================================================
-- 011_order_rate_snapshots.sql
-- Rate snapshots on orders.
--
-- tax_rate and commission_rate record the percentage actually applied at order
-- time, in the same unit as tax_configs.tax_rate and
-- restaurant_commission_configs.commission_rate (percent: 7.5 = 7.5%).
--
-- Additive only. Do not modify previously applied migrations.
-- =============================================================================

ALTER TABLE app.orders
    ADD COLUMN tax_rate        NUMERIC(6,4),
    ADD COLUMN commission_rate NUMERIC(6,4);

ALTER TABLE app.orders
    ADD CONSTRAINT ck_orders_tax_rate
        CHECK (tax_rate IS NULL OR tax_rate BETWEEN 0 AND 100),

    ADD CONSTRAINT ck_orders_commission_rate
        CHECK (commission_rate IS NULL OR commission_rate BETWEEN 0 AND 100),

    -- If a configuration was recorded, its rate snapshot must be recorded too.
    ADD CONSTRAINT ck_orders_tax_rate_snapshot
        CHECK (tax_config_id IS NULL OR tax_rate IS NOT NULL),

    ADD CONSTRAINT ck_orders_commission_rate_snapshot
        CHECK (restaurant_commission_config_id IS NULL OR commission_rate IS NOT NULL);

COMMENT ON COLUMN app.orders.tax_rate        IS 'Tax rate applied at order time, in percent (7.5 = 7.5%). Snapshot of tax_configs.tax_rate.';
COMMENT ON COLUMN app.orders.commission_rate IS 'Vendor commission rate applied at order time, in percent (15 = 15%). Snapshot of restaurant_commission_configs.commission_rate.';
