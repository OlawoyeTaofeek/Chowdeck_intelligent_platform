"""Integration tests for the PostgreSQL source schema (sql/postgres/*.sql).

What is proven here:
  * every migration is applied and unchanged,
  * the 19 expected tables exist, are documented and keep updated_at current,
  * a complete, valid order chain can be inserted,
  * each business rule rejects the bad row it exists to stop.

Test data uses a fictional market (ZZ / ZZZ, YY / YYY) and IDs from 9e9 upwards,
so it never collides with generated data. Everything is rolled back.
"""

from __future__ import annotations

import psycopg
import pytest

from chowdeck_intelligent_platform.db.migrations import status

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "countries",
    "cities",
    "neighborhoods",
    "delivery_zones",
    "market_launches",
    "tax_configs",
    "service_charge_configs",
    "delivery_fee_configs",
    "restaurant_commission_configs",
    "customers",
    "customer_addresses",
    "restaurants",
    "menu_items",
    "riders",
    "orders",
    "order_items",
    "payments",
    "deliveries",
    "reviews",
}

B = 9_000_000_000  # base for test IDs, far above anything the generator allocates
NOT_NULL = "23502"

SEED_SQL = f"""
INSERT INTO app.countries (country_code, country_name, default_currency)
VALUES ('ZZ', 'Testland', 'ZZZ'), ('YY', 'Otherland', 'YYY');
INSERT INTO app.cities (city_id, country_code, city_name, timezone)
VALUES ({B}+1, 'ZZ', 'Testville', 'Africa/Lagos'), ({B}+2, 'YY', 'Otherville', 'Africa/Nairobi');
INSERT INTO app.delivery_zones (delivery_zone_id, city_id, zone_code, zone_name)
VALUES ({B}+1, {B}+1, 'TST-1', 'Test Zone');
INSERT INTO app.neighborhoods (neighborhood_id, city_id, neighborhood_name, delivery_zone_id)
VALUES ({B}+1, {B}+1, 'Test Quarter', {B}+1);
INSERT INTO app.tax_configs (tax_config_id, country_code, tax_name, tax_rate, currency, effective_from)
VALUES ({B}+1, 'ZZ', 'VAT', 0.075, 'ZZZ', '2023-01-01');
INSERT INTO app.customers (customer_id, first_name, last_name, email, phone_number,
                           country_code, city_id, neighborhood_id)
VALUES ({B}+1, 'Ada', 'Test', 'ada@schema.test', '+999000000001', 'ZZ', {B}+1, {B}+1),
       ({B}+2, 'Bayo', 'Test', 'bayo@schema.test', '+999000000002', 'ZZ', {B}+1, {B}+1);
INSERT INTO app.customer_addresses (customer_address_id, customer_id, address_line,
                                    city_id, neighborhood_id, is_default)
VALUES ({B}+1, {B}+1, '1 Test Street', {B}+1, {B}+1, true);
INSERT INTO app.restaurants (restaurant_id, restaurant_name, cuisine_type, city, state, country,
                             address, country_code, city_id, delivery_zone_id)
VALUES ({B}+1, 'Test Kitchen', 'nigerian', 'Testville', 'Test', 'Testland', '2 Test St', 'ZZ', {B}+1, {B}+1),
       ({B}+2, 'Other Kitchen', 'grills_bbq', 'Testville', 'Test', 'Testland', '3 Test St', 'ZZ', {B}+1, {B}+1);
INSERT INTO app.riders (rider_id, first_name, last_name, phone_number, vehicle_type, city, state,
                        rider_status, joined_at, country_code, city_id, delivery_zone_id)
VALUES ({B}+1, 'Kola', 'Test', '+999000000101', 'motorcycle', 'Testville', 'Test', 'active',
        '2024-01-01', 'ZZ', {B}+1, {B}+1),
       ({B}+2, 'Femi', 'Test', '+999000000102', 'motorcycle', 'Testville', 'Test', 'active',
        '2024-01-01', 'ZZ', {B}+1, {B}+1);
INSERT INTO app.orders (order_id, order_reference, customer_id, restaurant_id, order_status,
                        subtotal, total_amount, currency, country_code, delivery_address,
                        delivery_city_id, delivery_address_id, tax_config_id, tax_rate,
                        ordered_at, completed_at)
VALUES ({B}+1, 'TEST-0001', {B}+1, {B}+1, 'delivered', 1000, 1000, 'ZZZ', 'ZZ', '1 Test Street',
        {B}+1, {B}+1, {B}+1, 0.075, '2025-01-01 12:00Z', '2025-01-01 12:45Z');
INSERT INTO app.payments (payment_id, order_id, payment_attempt_number, payment_method,
                          payment_status, amount, currency, paid_at)
VALUES ({B}+1, {B}+1, 1, 'mobile_money', 'successful', 1000, 'ZZZ', '2025-01-01 12:01Z');
INSERT INTO app.deliveries (delivery_id, order_id, rider_id, delivery_status,
                            assigned_at, pickup_at, delivered_at)
VALUES ({B}+1, {B}+1, {B}+1, 'delivered', '2025-01-01 12:10Z', '2025-01-01 12:25Z',
        '2025-01-01 12:45Z');
INSERT INTO app.reviews (review_id, order_id, customer_id, review_type, restaurant_id, rating)
VALUES ({B}+1, {B}+1, {B}+1, 'restaurant', {B}+1, 5);
INSERT INTO app.reviews (review_id, order_id, customer_id, review_type, rider_id, rating)
VALUES ({B}+2, {B}+1, {B}+1, 'rider', {B}+1, 4);
"""


def new_order(order_id: int, **overrides: object) -> str:
    """An INSERT for a minimal valid pending order, with column overrides."""
    cols = {
        "order_id": order_id,
        "order_reference": f"'TEST-{order_id}'",
        "customer_id": B + 1,
        "restaurant_id": B + 1,
        "order_status": "'pending'",
        "subtotal": 10,
        "total_amount": 10,
        "currency": "'ZZZ'",
        "country_code": "'ZZ'",
        "delivery_address": "'x'",
        "ordered_at": "'2025-01-02 12:00Z'",
    }
    cols.update(overrides)
    cols = {k: v for k, v in cols.items() if v is not None}
    return (
        f"INSERT INTO app.orders ({', '.join(cols)}) VALUES ({', '.join(map(str, cols.values()))})"
    )


@pytest.fixture()
def seeded(db: psycopg.Connection) -> psycopg.Connection:
    db.execute(SEED_SQL)
    return db


# --------------------------------------------------------------- structure
def test_all_migrations_applied_and_unchanged(db_dsn: str) -> None:
    not_applied = [(v, s) for v, s in status() if s != "applied"]
    assert not not_applied, f"Run `make migrate`: {not_applied}"


def test_expected_tables_exist(db: psycopg.Connection) -> None:
    rows = db.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'app' AND table_type = 'BASE TABLE'"
    ).fetchall()
    assert {r[0] for r in rows} == EXPECTED_TABLES


def test_every_table_is_documented(db: psycopg.Connection) -> None:
    rows = db.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'app' AND c.relkind = 'r' AND obj_description(c.oid) IS NULL"
    ).fetchall()
    assert rows == [], "Tables without COMMENT ON TABLE"


def test_every_table_has_updated_at_trigger(db: psycopg.Connection) -> None:
    rows = db.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'app' AND c.relkind = 'r' AND NOT EXISTS ("
        "  SELECT 1 FROM pg_trigger t WHERE t.tgrelid = c.oid "
        "  AND t.tgname = 'trg_' || c.relname || '_set_updated_at')"
    ).fetchall()
    assert rows == []


def test_updated_at_moves_on_change(seeded: psycopg.Connection) -> None:
    seeded.execute("UPDATE app.countries SET updated_at = '2000-01-01' WHERE country_code = 'ZZ'")
    seeded.execute(
        "UPDATE app.countries SET country_name = 'Testland II' WHERE country_code = 'ZZ'"
    )
    (ts,) = seeded.execute(
        "SELECT updated_at > '2020-01-01' FROM app.countries WHERE country_code = 'ZZ'"
    ).fetchone()
    assert ts


# --------------------------------------------------------------- happy path
def test_full_valid_order_chain_is_accepted(seeded: psycopg.Connection) -> None:
    (n,) = seeded.execute(f"SELECT count(*) FROM app.reviews WHERE order_id = {B}+1").fetchone()
    assert n == 2


# --------------------------------------------------------------- rules
BAD_ROWS = [
    # (case, statement, constraint expected to fire, or a SQLSTATE)
    (
        "tax rate written as a percent",
        (
            "INSERT INTO app.tax_configs (country_code, tax_name, tax_rate, currency, effective_from) "
            "VALUES ('ZZ', 'VAT', 7.5, 'ZZZ', '2024-01-01')"
        ),
        "ck_tax_configs_rate",
    ),
    (
        "customer city belongs to another country",
        (
            f"INSERT INTO app.customers (customer_id, first_name, last_name, email, phone_number, "
            f"country_code, city_id) VALUES ({B}+9, 'X', 'Y', 'x@schema.test', '+999000000009', 'YY', {B}+1)"
        ),
        "fk_customers_city_country",
    ),
    (
        "customer without a country",
        (
            f"INSERT INTO app.customers (customer_id, first_name, last_name, email, phone_number) "
            f"VALUES ({B}+9, 'X', 'Y', 'x@schema.test', '+999000000009')"
        ),
        NOT_NULL,
    ),
    (
        "duplicate email, different case",
        (
            f"INSERT INTO app.customers (customer_id, first_name, last_name, email, phone_number, "
            f"country_code) VALUES ({B}+9, 'X', 'Y', 'ADA@SCHEMA.TEST', '+999000000009', 'ZZ')"
        ),
        "uq_customers_email",
    ),
    (
        "restaurant with only a longitude",
        f"UPDATE app.restaurants SET latitude = NULL, longitude = 3.35 WHERE restaurant_id = {B}+1",
        "chk_restaurants_coordinates",
    ),
    (
        "order priced in another country's currency",
        new_order(B + 9, currency="'YYY'"),
        "fk_orders_country_currency",
    ),
    ("order with no currency", new_order(B + 9, currency=None), NOT_NULL),
    ("order total does not add up", new_order(B + 9, total_amount=999), "chk_orders_total_amount"),
    (
        "delivered order without completed_at",
        new_order(B + 9, order_status="'delivered'"),
        "ck_orders_delivered_has_completed_at",
    ),
    (
        "order accepted before it was placed",
        new_order(B + 9, accepted_at="'2025-01-01 12:00Z'"),
        "ck_orders_timeline",
    ),
    (
        "order delivered to another customer's address",
        new_order(B + 9, customer_id=B + 2, delivery_address_id=B + 1),
        "fk_orders_delivery_address",
    ),
    (
        "order line where qty x price != subtotal",
        (
            f"INSERT INTO app.order_items (order_id, menu_item_id, item_name, quantity, unit_price, "
            f"subtotal, total_amount) SELECT {B}+1, 0, 'x', 2, 100, 150, 150"
        ),
        "chk_order_items_subtotal",
    ),
    (
        "payment in a different currency from its order",
        (
            f"INSERT INTO app.payments (order_id, payment_attempt_number, payment_method, payment_status, "
            f"amount, currency) VALUES ({B}+1, 2, 'card', 'failed', 1000, 'YYY')"
        ),
        "fk_payments_order_currency",
    ),
    (
        "second successful payment for one order",
        (
            f"INSERT INTO app.payments (order_id, payment_attempt_number, payment_method, payment_status, "
            f"amount, currency, paid_at) VALUES ({B}+1, 2, 'card', 'successful', 1000, 'ZZZ', now())"
        ),
        "uq_payments_one_paid_per_order",
    ),
    (
        "delivered before it was picked up",
        f"UPDATE app.deliveries SET delivered_at = '2025-01-01 12:20Z' WHERE delivery_id = {B}+1",
        "chk_deliveries_timeline",
    ),
    (
        "review written by someone else",
        f"UPDATE app.reviews SET customer_id = {B}+2 WHERE review_id = {B}+1",
        "fk_reviews_order_customer",
    ),
    (
        "restaurant review for the wrong restaurant",
        f"UPDATE app.reviews SET restaurant_id = {B}+2 WHERE review_id = {B}+1",
        "fk_reviews_order_restaurant",
    ),
    (
        "rider review for a rider who did not deliver",
        f"UPDATE app.reviews SET rider_id = {B}+2 WHERE review_id = {B}+2",
        "fk_reviews_delivery_rider",
    ),
    (
        "customer_id changed after creation",
        f"UPDATE app.customers SET customer_id = {B}+99 WHERE customer_id = {B}+2",
        "integrity_constraint_violation",
    ),
]


@pytest.mark.parametrize(
    ("statement", "expected"), [pytest.param(s, e, id=case) for case, s, e in BAD_ROWS]
)
def test_bad_row_is_rejected(seeded: psycopg.Connection, statement: str, expected: str) -> None:
    with pytest.raises(psycopg.errors.IntegrityError) as exc_info:
        seeded.execute(statement)
    err = exc_info.value
    if expected == NOT_NULL:
        assert err.sqlstate == NOT_NULL
    elif expected == "integrity_constraint_violation":
        assert "immutable" in str(err)
    else:
        assert err.diag.constraint_name == expected, str(err)
