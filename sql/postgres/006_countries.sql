-- =============================================================================
-- 006_countries.sql
-- Creates the country reference table.
-- =============================================================================

CREATE TABLE app.countries (
    country_code CHAR(2) PRIMARY KEY,
    country_name VARCHAR(100) NOT NULL UNIQUE,
    default_currency CHAR(3) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT chk_countries_country_code
        CHECK (country_code ~ '^[A-Z]{2}$'),

    CONSTRAINT chk_countries_currency
        CHECK (default_currency ~ '^[A-Z]{3}$')
);