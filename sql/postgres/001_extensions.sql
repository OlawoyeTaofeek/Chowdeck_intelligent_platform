
-- =============================================================================
-- 001_extensions.sql
-- PostgreSQL extensions required by the Chowdeck Intelligence Platform.
--
-- citext   : Case-insensitive text for customer and rider email addresses.
-- pg_trgm  : Trigram-based similarity and fuzzy text search for restaurant
--            and menu item names.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

COMMENT ON EXTENSION citext IS 'Case-insensitive text for customer and rider email addresses.';
COMMENT ON EXTENSION pg_trgm IS 'Trigram-based similarity and fuzzy text search for restaurant and menu item names.';
