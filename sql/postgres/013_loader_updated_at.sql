-- =============================================================================
-- 013  Let bulk loaders keep an explicit updated_at
--
-- app.set_updated_at() always stamped updated_at := now(). That is right for the
-- application, but wrong for the synthetic-data generator and for backfills:
-- they replay history, so a row changed "in week 7 of the simulation" must carry
-- a week-7 timestamp, not the wall-clock time of the load. Otherwise every
-- incremental (updated_at-watermark) extract downstream would be meaningless.
--
-- A loader opts in for one transaction only:
--     SELECT set_config('app.preserve_updated_at', 'on', true);
-- and then sets updated_at itself. Without the setting nothing changes: every
-- other UPDATE still gets now(). The setting is transaction-local (the third
-- argument), so it can never leak into another session or transaction.
-- =============================================================================

CREATE OR REPLACE FUNCTION app.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_setting('app.preserve_updated_at', true) = 'on'
       AND NEW.updated_at IS DISTINCT FROM OLD.updated_at THEN
        RETURN NEW;  -- the loader supplied updated_at explicitly: keep it
    END IF;

    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

COMMENT ON FUNCTION app.set_updated_at() IS
    'Sets updated_at to now() on UPDATE. A loader replaying history may keep its own '
    'updated_at by running set_config(''app.preserve_updated_at'', ''on'', true) in its transaction.';
