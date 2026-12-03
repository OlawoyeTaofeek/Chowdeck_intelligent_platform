-- =============================================================================
-- 005_triggers.sql
-- Keeps updated_at accurate on every UPDATE so downstream incremental loads
-- (watermark on updated_at) never miss a changed row.
-- =============================================================================

CREATE OR REPLACE FUNCTION app.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'customers', 'restaurants', 'menu_items', 'riders', 'service_charge_configs', 'orders', 'order_items', 'payments', 'deliveries', 'reviews'
    ]
    LOOP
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
-- Immutable columns
-- Rejects any UPDATE that changes the named column. Reusable: pass the column
-- name as the trigger argument.
-- =============================================================================

CREATE OR REPLACE FUNCTION app.prevent_column_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    col text := TG_ARGV[0];
BEGIN
    IF to_jsonb(NEW) -> col IS DISTINCT FROM to_jsonb(OLD) -> col THEN
        RAISE EXCEPTION '%.% is immutable and cannot be updated', TG_TABLE_NAME, col
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_customers_immutable_customer_id ON app.customers;
CREATE TRIGGER trg_customers_immutable_customer_id
    BEFORE UPDATE OF customer_id ON app.customers
    FOR EACH ROW
    EXECUTE FUNCTION app.prevent_column_update('customer_id');