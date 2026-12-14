"""Typed records matching the Chowdeck PostgreSQL source schema.

These dataclasses represent database rows, not ORM models.
Field names and types follow the PostgreSQL schema.

Nullable database columns use Optional types.
Database defaults are represented explicitly in generated records.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any


# =============================================================================
# Reference data
# =============================================================================


@dataclass(frozen=True, slots=True)
class Country:
    country_code: str
    country_name: str
    default_currency: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Geography
# =============================================================================


@dataclass(frozen=True, slots=True)
class City:
    city_id: int
    country_code: str
    city_name: str
    state_region: str | None
    timezone: str
    latitude: Decimal | None
    longitude: Decimal | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Neighborhood:
    neighborhood_id: int
    city_id: int
    neighborhood_name: str
    latitude: Decimal | None
    longitude: Decimal | None
    delivery_zone_id: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DeliveryZone:
    delivery_zone_id: int
    city_id: int
    zone_code: str
    zone_name: str
    latitude: Decimal | None
    longitude: Decimal | None
    coverage_radius_km: Decimal | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Customers
# =============================================================================


@dataclass(frozen=True, slots=True)
class Customer:
    customer_id: int
    first_name: str
    last_name: str
    email: str
    phone_number: str
    email_verified: bool
    phone_verified: bool
    gender: str | None
    date_of_birth: date | None
    city: str | None
    state: str | None
    country: str | None
    country_code: str | None
    city_id: int | None
    neighborhood_id: int | None
    signup_channel: str | None
    signup_at: datetime
    customer_status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CustomerAddress:
    customer_address_id: int
    customer_id: int
    label: str
    address_line: str
    landmark: str | None
    city_id: int
    neighborhood_id: int | None
    latitude: Decimal | None
    longitude: Decimal | None
    is_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Restaurants
# =============================================================================


@dataclass(frozen=True, slots=True)
class Restaurant:
    restaurant_id: int
    restaurant_name: str
    description: str | None
    business_name: str | None
    business_registration_number: str | None
    logo_url: str | None
    banner_url: str | None
    cuisine_type: str
    phone_number: str | None
    email: str | None
    city: str
    state: str
    country: str
    country_code: str | None
    city_id: int
    neighborhood_id: int | None
    delivery_zone_id: int | None
    address: str
    latitude: Decimal | None
    longitude: Decimal | None
    rating: Decimal | None
    rating_count: int
    restaurant_status: str
    restaurant_tier: str
    commission_rate: Decimal
    avg_prep_time_minutes: int | None
    min_order_amount: Decimal
    accepting_orders: bool
    opens_at: time | None
    closes_at: time | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Menu items
# =============================================================================


@dataclass(frozen=True, slots=True)
class MenuItem:
    menu_item_id: int
    restaurant_id: int
    item_name: str
    description: str | None
    category: str | None
    price: Decimal
    image_url: str | None
    preparation_time_minutes: int | None
    calories: int | None
    is_available: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Riders
# =============================================================================


@dataclass(frozen=True, slots=True)
class Rider:
    rider_id: int
    first_name: str
    last_name: str
    phone_number: str
    email: str | None
    date_of_birth: date | None
    vehicle_type: str
    vehicle_number: str | None
    city: str
    state: str
    country_code: str | None
    city_id: int
    delivery_zone_id: int | None
    rider_status: str
    availability_status: str
    rating: Decimal | None
    joined_at: datetime
    last_active_at: datetime | None
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Market configuration
# =============================================================================


@dataclass(frozen=True, slots=True)
class MarketLaunch:
    market_launch_id: int
    city_id: int
    launch_date: date
    launch_status: str
    launch_notes: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class TaxConfig:
    tax_config_id: int
    country_code: str
    tax_name: str
    tax_type: str
    tax_rate: Decimal
    currency: str
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DeliveryFeeConfig:
    delivery_fee_config_id: int
    delivery_zone_id: int
    currency: str
    min_distance_km: Decimal | None
    max_distance_km: Decimal | None
    base_fee: Decimal
    per_km_fee: Decimal
    minimum_fee: Decimal
    maximum_fee: Decimal | None
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class RestaurantCommissionConfig:
    restaurant_commission_config_id: int
    country_code: str
    restaurant_tier: str
    commission_rate: Decimal
    currency: str
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Service charge configurations
# =============================================================================


@dataclass(frozen=True, slots=True)
class ServiceChargeConfig:
    service_charge_config_id: int
    name: str
    charge_type: str
    percentage_rate: Decimal | None
    flat_amount: Decimal | None
    min_amount: Decimal | None
    max_amount: Decimal | None
    currency: str
    country_code: str | None
    effective_from: datetime
    effective_to: datetime | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Orders
# =============================================================================


@dataclass(frozen=True, slots=True)
class Order:
    order_id: int
    order_reference: str
    customer_id: int
    restaurant_id: int
    order_status: str
    order_channel: str | None
    scheduled_for: datetime | None
    is_scheduled: bool

    # Pricing
    subtotal: Decimal
    delivery_fee: Decimal
    service_charge_config_id: int | None
    service_charge_rate: Decimal | None
    service_charge: Decimal
    tax_config_id: int | None
    tax_rate: Decimal | None
    vat_amount: Decimal
    discount_amount: Decimal
    promo_code: str | None
    total_amount: Decimal
    restaurant_commission_config_id: int | None
    commission_rate: Decimal | None
    vendor_commission_amount: Decimal
    currency: str
    country_code: str | None
    delivery_fee_config_id: int | None

    # Delivery destination snapshot
    delivery_address_id: int | None
    delivery_address: str
    delivery_city_id: int | None
    delivery_neighborhood_id: int | None
    delivery_zone_id: int | None
    delivery_city: str | None
    delivery_state: str | None
    delivery_latitude: Decimal | None
    delivery_longitude: Decimal | None
    customer_note: str | None

    # Lifecycle
    ordered_at: datetime
    accepted_at: datetime | None
    ready_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    cancelled_by: str | None
    cancellation_reason: str | None

    created_at: datetime
    updated_at: datetime
    # Added by an app release mid-run (PipelineProblems.schema_release_batch): the column
    # does not exist in Postgres before that week, and the writer leaves it out until then.
    rider_tip: Decimal | None = None


# =============================================================================
# Order items
# =============================================================================


@dataclass(frozen=True, slots=True)
class OrderItem:
    order_item_id: int
    order_id: int
    menu_item_id: int
    item_name: str
    quantity: int
    discount_amount: Decimal
    unit_price: Decimal
    subtotal: Decimal
    total_amount: Decimal
    special_instructions: str | None
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Payments
# =============================================================================


@dataclass(frozen=True, slots=True)
class Payment:
    payment_id: int
    order_id: int
    payment_attempt_number: int
    payment_method: str
    payment_provider: str | None
    payment_status: str
    amount: Decimal
    refunded_amount: Decimal
    currency: str
    transaction_ref: str | None
    failure_reason: str | None
    paid_at: datetime | None
    refunded_at: datetime | None
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Deliveries
# =============================================================================


@dataclass(frozen=True, slots=True)
class Delivery:
    delivery_id: int
    order_id: int
    rider_id: int | None
    delivery_status: str
    distance_km: Decimal | None
    arrived_at_pickup_at: datetime | None
    assigned_at: datetime | None
    pickup_at: datetime | None
    delivered_at: datetime | None
    estimated_delivery_at: datetime | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Reviews
# =============================================================================


@dataclass(frozen=True, slots=True)
class Review:
    review_id: int
    order_id: int
    customer_id: int
    review_type: str
    restaurant_id: int | None
    rider_id: int | None
    rating: int
    review_text: str | None
    review_at: datetime
    created_at: datetime
    updated_at: datetime


# =============================================================================
# Record utilities
# =============================================================================


GeneratedRecord = (
    Country
    | City
    | Neighborhood
    | DeliveryZone
    | Customer
    | CustomerAddress
    | Restaurant
    | MenuItem
    | Rider
    | MarketLaunch
    | TaxConfig
    | DeliveryFeeConfig
    | RestaurantCommissionConfig
    | ServiceChargeConfig
    | Order
    | OrderItem
    | Payment
    | Delivery
    | Review
)


def record_to_dict(record: GeneratedRecord) -> dict[str, Any]:
    """Convert a generated record into a dictionary."""
    return asdict(record)