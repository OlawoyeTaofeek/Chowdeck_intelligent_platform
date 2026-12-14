-- =============================================================================
-- 014  Simulation answer key (schema sim) + same-timestamp loader updates
--
-- The generator writes the source one simulated week at a time. Rows do not
-- stay as first written: orders complete or get refunded next week, reviews
-- arrive days later, a job rewrites a value without moving updated_at.
-- (No hard deletes: an updated_at extract cannot see them without CDC.)
-- Every such change is planned when its row is generated and stored here, then
-- applied in the week it happens (apply_batch), in that week's transaction.
--
-- sim.changes is therefore also the ANSWER KEY: it says exactly what changed in
-- the source and when, so `make audit` can check what the pipeline caught.
-- dlt extracts only schema app, so nothing in sim ever reaches the lake.
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS sim;

CREATE TABLE IF NOT EXISTS sim.changes (
    change_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    problem       TEXT        NOT NULL,   -- order_lifecycle | same_ts_update | ...
    table_name    TEXT        NOT NULL,   -- table in schema app
    pk            BIGINT      NOT NULL,   -- primary key of the changed row
    op            TEXT        NOT NULL CHECK (op IN ('upsert')),
    origin_batch  INT         NOT NULL,   -- week whose generation planned the change
    apply_batch   INT         NOT NULL,   -- week the change is applied in
    effective_at  TIMESTAMPTZ NOT NULL,   -- when it happens (the row's updated_at for upserts)
    payload       JSONB       NOT NULL,   -- the full row after the change
    CHECK (apply_batch >= origin_batch),
    UNIQUE (table_name, pk, apply_batch, op)  -- one change per row per week
);

CREATE INDEX IF NOT EXISTS ix_sim_changes_apply  ON sim.changes (apply_batch);
CREATE INDEX IF NOT EXISTS ix_sim_changes_origin ON sim.changes (origin_batch);

CREATE TABLE IF NOT EXISTS sim.batches (
    batch_no     INT         PRIMARY KEY,
    window_start TIMESTAMPTZ NOT NULL,
    window_end   TIMESTAMPTZ NOT NULL,     -- simulation time once the week is loaded
    loaded_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON SCHEMA sim IS
    'Synthetic-data answer key (never extracted): what the generator changed in app, and when.';

-- A loader with app.preserve_updated_at = 'on' now keeps its updated_at even when
-- it is unchanged: that is how a "same-timestamp update" is simulated (a job that
-- rewrites a column but not updated_at). Outside such a transaction nothing changes.
CREATE OR REPLACE FUNCTION app.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_setting('app.preserve_updated_at', true) = 'on' THEN
        RETURN NEW;  -- the loader set updated_at itself: keep it
    END IF;

    NEW.updated_at := now();
    RETURN NEW;
END;
$$;
