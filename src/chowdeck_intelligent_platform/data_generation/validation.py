"""Data integrity validation for Chowdeck synthetic source records.

The validator checks record-level rules, reference integrity, configuration
snapshots, and business relationships before generated batches are persisted.

Design notes
------------
* PostgreSQL remains the final authority for constraints and concurrent writes.
* ValidationContext keeps reference records and compact uniqueness indexes,
  not every transactional child row.
* Parent/reference records must be registered before dependent batches.
* Order-item reconciliation is performed only when the caller declares an
  order's item set complete via ``finalize_order_ids``.
* Register records only after the corresponding database transaction commits.
* Per-batch cost depends on the batch size, not on how many records the
  context already holds (lookups are O(1) against context + batch).
"""

from __future__ import annotations

import re
from collections import ChainMap, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Iterator, TypeAlias

from .models import (
    Country,
    City,
    Neighborhood,
    DeliveryZone,
    Customer,
    CustomerAddress,
    Restaurant,
    MenuItem,
    Rider,
    MarketLaunch,
    TaxConfig,
    DeliveryFeeConfig,
    RestaurantCommissionConfig,
    ServiceChargeConfig,
    Order,
    OrderItem,
    Payment,
    Delivery,
    Review,
    GeneratedRecord,
)

# =============================================================================
# Constants -- keep aligned with the corresponding PostgreSQL CHECK constraints
# =============================================================================

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
COUNTRY_CODE_PATTERN = re.compile(r"^[A-Z]{2}$")
CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
CENT = Decimal("0.01")

# Issues shown in the exception message; the full list stays on `.issues`.
MAX_ISSUES_IN_MESSAGE = 25

CUSTOMER_STATUSES = {"active", "inactive", "suspended"}
GENDERS = {"male", "female", "other", "prefer_not_to_say"}
SIGNUP_CHANNELS = {"ios", "android", "web"}

RESTAURANT_CUISINES = {
    "nigerian", "grills_bbq", "fast_food", "chinese", "continental",
    "italian", "indian", "lebanese_middle_eastern", "asian_other",
    "seafood", "bakery_pastries", "desserts_ice_cream", "coffee_cafe",
    "breakfast_brunch", "healthy_vegetarian", "drinks_smoothies", "other",
}
RESTAURANT_STATUSES = {"active", "inactive", "suspended"}
RIDER_VEHICLES = {"bicycle", "motorcycle", "car", "van", "on_foot"}
RIDER_STATUSES = {"onboarding", "active", "inactive", "suspended"}
RIDER_AVAILABILITY = {"offline", "available", "on_delivery"}

MARKET_LAUNCH_STATUSES = {"planned", "active", "paused", "closed"}
TAX_TYPES = {"vat", "sales_tax", "gst", "other"}
SERVICE_CHARGE_TYPES = {"percentage", "flat"}
ORDER_STATUSES = {
    "pending", "accepted", "preparing", "ready_for_pickup",
    "out_for_delivery", "delivered", "cancelled", "refunded",
}
ORDER_CHANNELS = {"ios", "android", "web"}
CANCELLED_BY = {"customer", "restaurant", "rider", "system", "support"}
# NOTE: 'mobile_money' must also be allowed by the payments CHECK constraint
# in 003_constraints.sql, otherwise PostgreSQL will reject those rows.
PAYMENT_METHODS = {"card", "bank_transfer", "wallet", "cash", "mobile_money"}
PAYMENT_STATUSES = {
    "pending", "successful", "failed", "refunded", "partially_refunded",
}
DELIVERY_STATUSES = {
    "pending_assignment", "assigned", "picked_up", "in_transit",
    "delivered", "failed", "cancelled",
}
REVIEW_TYPES = {"restaurant", "rider"}


# =============================================================================
# Issues and exceptions
# =============================================================================

@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One validation failure, suitable for logs and test assertions."""

    record_type: str
    record_id: int | str
    field: str
    message: str

    def __str__(self) -> str:
        return (
            f"{self.record_type}[{self.record_id}]."
            f"{self.field}: {self.message}"
        )


class DataValidationError(Exception):
    """Raised when one or more generated records fail validation."""

    def __init__(self, issues: list[ValidationIssue]) -> None:
        self.issues = issues
        shown = "\n".join(str(i) for i in issues[:MAX_ISSUES_IN_MESSAGE])
        hidden = len(issues) - MAX_ISSUES_IN_MESSAGE
        suffix = f"\n... and {hidden} more" if hidden > 0 else ""
        super().__init__(
            f"Data validation failed with {len(issues)} issue(s):\n{shown}{suffix}"
        )


# =============================================================================
# Context: compact reference indexes and global unique-key indexes
# =============================================================================

_RecordKey: TypeAlias = tuple[object, ...]


class ValidationContext:
    """Reference state shared across batches.

    Register parent/reference entities first. The context intentionally keeps
    transactional child rows (order items, payments and reviews) out of memory.
    Orders and deliveries are retained because later batches may reference them.

    For very large profiles, global uniqueness should ultimately be delegated
    to PostgreSQL or a persistent key store; this in-memory context is intended
    for local generation and controlled development batches.
    """

    _ID_FIELDS = {
        Country: "country_code",
        City: "city_id",
        Neighborhood: "neighborhood_id",
        DeliveryZone: "delivery_zone_id",
        Customer: "customer_id",
        CustomerAddress: "customer_address_id",
        Restaurant: "restaurant_id",
        MenuItem: "menu_item_id",
        Rider: "rider_id",
        MarketLaunch: "market_launch_id",
        TaxConfig: "tax_config_id",
        DeliveryFeeConfig: "delivery_fee_config_id",
        RestaurantCommissionConfig: "restaurant_commission_config_id",
        ServiceChargeConfig: "service_charge_config_id",
        Order: "order_id",
        OrderItem: "order_item_id",
        Payment: "payment_id",
        Delivery: "delivery_id",
        Review: "review_id",
    }

    # Each entry is a tuple of unique constraints; each constraint is a tuple
    # of column names.
    _UNIQUE_FIELDS: dict[type, tuple[tuple[str, ...], ...]] = {
        Country: (("country_name",),),
        City: (("country_code", "city_name"),),
        Neighborhood: (("city_id", "neighborhood_name"),),
        DeliveryZone: (("city_id", "zone_code"),),
        Customer: (("email",), ("phone_number",)),
        CustomerAddress: (),
        Restaurant: (),
        MenuItem: (),
        Rider: (("phone_number",), ("email",)),
        MarketLaunch: (("city_id",),),
        TaxConfig: (),
        DeliveryFeeConfig: (),
        RestaurantCommissionConfig: (),
        ServiceChargeConfig: (),
        Order: (("order_reference",),),
        OrderItem: (),
        Payment: (
            ("order_id", "payment_attempt_number"),
            ("transaction_ref",),
        ),
        Delivery: (("order_id",),),
        Review: (("order_id", "review_type"),),
    }

    def __init__(self) -> None:
        self.records_by_type: dict[type, dict[object, GeneratedRecord]] = {
            cls: {} for cls in self._ID_FIELDS
        }
        self.unique_values: dict[
            tuple[type, tuple[str, ...]], dict[_RecordKey, int | str]
        ] = defaultdict(dict)

        # Customer -> id of its active default saved address.
        self.default_address_by_customer: dict[int, int] = {}

        # Convenient named indexes used by callers and validation.
        self.countries_by_code: dict[str, Country] = {}
        self.cities_by_id: dict[int, City] = {}
        self.neighborhoods_by_id: dict[int, Neighborhood] = {}
        self.delivery_zones_by_id: dict[int, DeliveryZone] = {}
        self.customers_by_id: dict[int, Customer] = {}
        self.addresses_by_id: dict[int, CustomerAddress] = {}
        self.restaurants_by_id: dict[int, Restaurant] = {}
        self.menu_items_by_id: dict[int, MenuItem] = {}
        self.riders_by_id: dict[int, Rider] = {}
        self.market_launches_by_id: dict[int, MarketLaunch] = {}
        self.tax_configs_by_id: dict[int, TaxConfig] = {}
        self.delivery_fee_configs_by_id: dict[int, DeliveryFeeConfig] = {}
        self.commission_configs_by_id: dict[int, RestaurantCommissionConfig] = {}
        self.service_configs_by_id: dict[int, ServiceChargeConfig] = {}
        self.orders_by_id: dict[int, Order] = {}
        self.deliveries_by_order: dict[int, Delivery] = {}

    def iter_records(self) -> Iterator[GeneratedRecord]:
        """Yield retained records once each."""
        for index in self.records_by_type.values():
            yield from index.values()

    def get(self, cls: type, key: object) -> GeneratedRecord | None:
        return self.records_by_type.get(cls, {}).get(key)

    def add_records(self, records: Iterable[GeneratedRecord]) -> None:
        """Register a validated batch after its database write has committed."""
        for record in records:
            cls = type(record)
            if cls not in self._ID_FIELDS:
                raise TypeError(f"Unsupported generated record type: {cls!r}")

            id_field = self._ID_FIELDS[cls]
            record_id = getattr(record, id_field)
            self.records_by_type[cls][record_id] = record

            for fields in self._UNIQUE_FIELDS[cls]:
                key = tuple(getattr(record, field) for field in fields)
                # PostgreSQL UNIQUE permits multiple NULL-containing keys.
                if any(value is None for value in key):
                    continue
                self.unique_values[(cls, fields)][key] = record_id

            if isinstance(record, Country):
                self.countries_by_code[record.country_code] = record
            elif isinstance(record, City):
                self.cities_by_id[record.city_id] = record
            elif isinstance(record, Neighborhood):
                self.neighborhoods_by_id[record.neighborhood_id] = record
            elif isinstance(record, DeliveryZone):
                self.delivery_zones_by_id[record.delivery_zone_id] = record
            elif isinstance(record, Customer):
                self.customers_by_id[record.customer_id] = record
            elif isinstance(record, CustomerAddress):
                self.addresses_by_id[record.customer_address_id] = record
                if record.is_active and record.is_default:
                    self.default_address_by_customer[record.customer_id] = (
                        record.customer_address_id
                    )
            elif isinstance(record, Restaurant):
                self.restaurants_by_id[record.restaurant_id] = record
            elif isinstance(record, MenuItem):
                self.menu_items_by_id[record.menu_item_id] = record
            elif isinstance(record, Rider):
                self.riders_by_id[record.rider_id] = record
            elif isinstance(record, MarketLaunch):
                self.market_launches_by_id[record.market_launch_id] = record
            elif isinstance(record, TaxConfig):
                self.tax_configs_by_id[record.tax_config_id] = record
            elif isinstance(record, DeliveryFeeConfig):
                self.delivery_fee_configs_by_id[record.delivery_fee_config_id] = record
            elif isinstance(record, RestaurantCommissionConfig):
                self.commission_configs_by_id[
                    record.restaurant_commission_config_id
                ] = record
            elif isinstance(record, ServiceChargeConfig):
                self.service_configs_by_id[
                    record.service_charge_config_id
                ] = record
            elif isinstance(record, Order):
                self.orders_by_id[record.order_id] = record
            elif isinstance(record, Delivery):
                self.deliveries_by_order[record.order_id] = record


# =============================================================================
# Validator
# =============================================================================

class DataValidator:
    """Validate one batch against itself and previously registered references."""

    def __init__(
        self,
        context: ValidationContext | None = None,
        *,
        as_of_date: date | None = None,
    ) -> None:
        self.context = context if context is not None else ValidationContext()
        self.as_of_date = as_of_date or date.today()
        self.issues: list[ValidationIssue] = []

    def _add(
        self,
        record: object,
        record_type: str,
        record_id: int | str,
        field: str,
        message: str,
    ) -> None:
        self.issues.append(
            ValidationIssue(record_type, record_id, field, message)
        )

    @staticmethod
    def _money(value: Decimal) -> Decimal:
        return value.quantize(CENT, rounding=ROUND_HALF_UP)

    @staticmethod
    def _coordinates_valid(
        latitude: Decimal | None,
        longitude: Decimal | None,
    ) -> bool:
        if latitude is None and longitude is None:
            return True
        if latitude is None or longitude is None:
            return False
        return (
            Decimal("-90") <= latitude <= Decimal("90")
            and Decimal("-180") <= longitude <= Decimal("180")
        )

    @staticmethod
    def _period_valid(start: datetime, end: datetime | None) -> bool:
        return end is None or end > start

    @staticmethod
    def _effective_at(config: object, instant: datetime) -> bool:
        start = getattr(config, "effective_from")
        end = getattr(config, "effective_to")
        return start <= instant and (end is None or instant < end)

    def _unique_check(
        self,
        records: list[GeneratedRecord],
        cls: type,
        fields: tuple[str, ...],
        id_field: str,
    ) -> None:
        """Check one UNIQUE constraint (``fields``) for a record class."""
        seen: dict[_RecordKey, int | str] = {}
        prior = self.context.unique_values.get((cls, fields), {})
        for record in records:
            if type(record) is not cls:
                continue
            key = tuple(getattr(record, field) for field in fields)
            if any(value is None for value in key):
                continue
            record_id = getattr(record, id_field)
            conflict = prior.get(key, seen.get(key))
            if conflict is not None:
                self._add(
                    record, cls.__name__, record_id, ",".join(fields),
                    f"Duplicate value; conflicts with record {conflict}",
                )
            else:
                seen[key] = record_id

    def _pk_check(
        self,
        records: list[GeneratedRecord],
        cls: type,
        id_field: str,
    ) -> None:
        seen: set[object] = set()
        prior = self.context.records_by_type[cls]
        for record in records:
            if type(record) is not cls:
                continue
            value = getattr(record, id_field)
            if value in prior or value in seen:
                self._add(
                    record, cls.__name__, value, id_field,
                    "Duplicate primary key",
                )
            seen.add(value)

    def validate(
        self,
        records: Iterable[GeneratedRecord],
        *,
        raise_on_error: bool = True,
        register: bool = True,
        finalize_order_ids: Iterable[int] | None = None,
    ) -> list[ValidationIssue]:
        """Validate a batch.

        ``register=False`` is recommended when the caller writes to PostgreSQL
        separately. After a successful commit, call ``context.add_records``.
        ``finalize_order_ids`` declares that all order items for those orders
        are present in this batch, allowing subtotal reconciliation.
        """
        self.issues = []
        batch = list(records)
        finalize_ids = set(finalize_order_ids or ())

        # Group the batch by type; reject unsupported values early rather than
        # failing in a later lookup.
        supported = set(ValidationContext._ID_FIELDS)
        by_type: dict[type, list] = defaultdict(list)
        for record in batch:
            cls = type(record)
            if cls not in supported:
                raise TypeError(f"Unsupported generated record: {cls!r}")
            by_type[cls].append(record)

        ctx = self.context.records_by_type

        # Lookups see the registered context first, then this batch. Building
        # them costs O(batch), not O(everything registered so far).
        def index(cls: type, field: str) -> ChainMap:
            local: dict = {}
            for row in by_type.get(cls, ()):
                local.setdefault(getattr(row, field), row)
            return ChainMap(ctx[cls], local)

        def everything(cls: type) -> list:
            return list(ctx[cls].values()) + by_type.get(cls, [])

        country_by_code = index(Country, "country_code")
        city_by_id = index(City, "city_id")
        neighborhood_by_id = index(Neighborhood, "neighborhood_id")
        zone_by_id = index(DeliveryZone, "delivery_zone_id")
        customer_by_id = index(Customer, "customer_id")
        address_by_id = index(CustomerAddress, "customer_address_id")
        restaurant_by_id = index(Restaurant, "restaurant_id")
        menu_item_by_id = index(MenuItem, "menu_item_id")
        rider_by_id = index(Rider, "rider_id")
        tax_by_id = index(TaxConfig, "tax_config_id")
        fee_by_id = index(DeliveryFeeConfig, "delivery_fee_config_id")
        commission_by_id = index(
            RestaurantCommissionConfig, "restaurant_commission_config_id"
        )
        service_by_id = index(ServiceChargeConfig, "service_charge_config_id")
        order_by_id = index(Order, "order_id")

        local_deliveries: dict = {}
        for row in by_type.get(Delivery, ()):
            local_deliveries.setdefault(row.order_id, row)
        delivery_by_order = ChainMap(
            self.context.deliveries_by_order, local_deliveries
        )

        # Primary keys for all record types.
        id_fields = ValidationContext._ID_FIELDS
        for cls, id_field in id_fields.items():
            if by_type.get(cls):
                self._pk_check(by_type[cls], cls, id_field)

        # Business UNIQUE constraints. Database remains authoritative.
        for cls, constraints in ValidationContext._UNIQUE_FIELDS.items():
            if not by_type.get(cls):
                continue
            for fields in constraints:
                self._unique_check(by_type[cls], cls, fields, id_fields[cls])

        # ------------------------------------------------------------------
        # Country and geography
        # ------------------------------------------------------------------
        for r in batch:
            if isinstance(r, Country):
                if not COUNTRY_CODE_PATTERN.fullmatch(r.country_code):
                    self._add(r, "Country", r.country_code, "country_code",
                              "Must contain two uppercase letters")
                if not CURRENCY_PATTERN.fullmatch(r.default_currency):
                    self._add(r, "Country", r.country_code, "default_currency",
                              "Must contain three uppercase letters")
                if not r.country_name.strip():
                    self._add(r, "Country", r.country_code, "country_name",
                              "Cannot be blank")

            elif isinstance(r, City):
                if r.country_code not in country_by_code:
                    self._add(r, "City", r.city_id, "country_code",
                              "Country does not exist")
                if not r.city_name.strip():
                    self._add(r, "City", r.city_id, "city_name",
                              "Cannot be blank")
                if not r.timezone.strip():
                    self._add(r, "City", r.city_id, "timezone",
                              "Timezone cannot be blank")
                if not self._coordinates_valid(r.latitude, r.longitude):
                    self._add(r, "City", r.city_id, "coordinates",
                              "Invalid latitude/longitude pair")

            elif isinstance(r, Neighborhood):
                if r.city_id not in city_by_id:
                    self._add(r, "Neighborhood", r.neighborhood_id, "city_id",
                              "City does not exist")
                if not r.neighborhood_name.strip():
                    self._add(r, "Neighborhood", r.neighborhood_id,
                              "neighborhood_name", "Cannot be blank")
                if not self._coordinates_valid(r.latitude, r.longitude):
                    self._add(r, "Neighborhood", r.neighborhood_id,
                              "coordinates", "Invalid latitude/longitude pair")
                if r.delivery_zone_id is not None:
                    zone = zone_by_id.get(r.delivery_zone_id)
                    if zone is None:
                        self._add(r, "Neighborhood", r.neighborhood_id,
                                  "delivery_zone_id", "Delivery zone does not exist")
                    elif zone.city_id != r.city_id:
                        self._add(r, "Neighborhood", r.neighborhood_id,
                                  "delivery_zone_id",
                                  "Delivery zone must belong to the same city")

            elif isinstance(r, DeliveryZone):
                if r.city_id not in city_by_id:
                    self._add(r, "DeliveryZone", r.delivery_zone_id, "city_id",
                              "City does not exist")
                if not r.zone_code.strip() or not r.zone_name.strip():
                    self._add(r, "DeliveryZone", r.delivery_zone_id,
                              "zone_code/zone_name", "Cannot be blank")
                if not self._coordinates_valid(r.latitude, r.longitude):
                    self._add(r, "DeliveryZone", r.delivery_zone_id,
                              "coordinates", "Invalid latitude/longitude pair")
                if (
                    r.coverage_radius_km is not None
                    and r.coverage_radius_km <= ZERO
                ):
                    self._add(r, "DeliveryZone", r.delivery_zone_id,
                              "coverage_radius_km", "Must be positive")

        # ------------------------------------------------------------------
        # Customers and saved addresses
        # ------------------------------------------------------------------
        for r in batch:
            if isinstance(r, Customer):
                if not EMAIL_PATTERN.fullmatch(r.email):
                    self._add(r, "Customer", r.customer_id, "email",
                              "Invalid email format")
                if not r.phone_number.strip():
                    self._add(r, "Customer", r.customer_id, "phone_number",
                              "Cannot be blank")
                if r.customer_status not in CUSTOMER_STATUSES:
                    self._add(r, "Customer", r.customer_id, "customer_status",
                              "Invalid customer status")
                if r.gender is not None and r.gender not in GENDERS:
                    self._add(r, "Customer", r.customer_id, "gender",
                              "Invalid gender")
                if r.signup_channel is not None and r.signup_channel not in SIGNUP_CHANNELS:
                    self._add(r, "Customer", r.customer_id, "signup_channel",
                              "Invalid signup channel")
                if r.date_of_birth is not None and not (
                    date(1900, 1, 1) <= r.date_of_birth <= self.as_of_date
                ):
                    self._add(r, "Customer", r.customer_id, "date_of_birth",
                              "Date outside allowed range")
                if r.country_code is not None and r.country_code not in country_by_code:
                    self._add(r, "Customer", r.customer_id, "country_code",
                              "Country does not exist")
                if r.city_id is not None:
                    city = city_by_id.get(r.city_id)
                    if city is None:
                        self._add(r, "Customer", r.customer_id, "city_id",
                                  "City does not exist")
                    elif r.country_code and city.country_code != r.country_code:
                        self._add(r, "Customer", r.customer_id, "city_id",
                                  "City belongs to a different country")
                if r.neighborhood_id is not None:
                    neighborhood = neighborhood_by_id.get(r.neighborhood_id)
                    if neighborhood is None:
                        self._add(r, "Customer", r.customer_id, "neighborhood_id",
                                  "Neighborhood does not exist")
                    elif r.city_id is None or neighborhood.city_id != r.city_id:
                        self._add(r, "Customer", r.customer_id, "neighborhood_id",
                                  "Neighborhood must belong to the customer's city")

            elif isinstance(r, CustomerAddress):
                if r.customer_id not in customer_by_id:
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "customer_id", "Customer does not exist")
                if r.city_id not in city_by_id:
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "city_id", "City does not exist")
                if not r.address_line.strip():
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "address_line", "Cannot be blank")
                if r.label not in {"home", "work", "other"}:
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "label", "Must be home, work or other")
                if not self._coordinates_valid(r.latitude, r.longitude):
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "coordinates", "Invalid latitude/longitude pair")
                if r.is_default and not r.is_active:
                    self._add(r, "CustomerAddress", r.customer_address_id,
                              "is_default", "A default address must be active")
                if r.neighborhood_id is not None:
                    neighborhood = neighborhood_by_id.get(r.neighborhood_id)
                    if neighborhood is None:
                        self._add(r, "CustomerAddress", r.customer_address_id,
                                  "neighborhood_id", "Neighborhood does not exist")
                    elif neighborhood.city_id != r.city_id:
                        self._add(r, "CustomerAddress", r.customer_address_id,
                                  "neighborhood_id",
                                  "Neighborhood must belong to the address city")

        # At most one active default address per customer, across the
        # registered context and this batch.
        seen_defaults: dict[int, int] = {}
        known_defaults = self.context.default_address_by_customer
        for address in by_type.get(CustomerAddress, ()):
            if not (address.is_active and address.is_default):
                continue
            previous = seen_defaults.get(
                address.customer_id, known_defaults.get(address.customer_id)
            )
            if previous is not None and previous != address.customer_address_id:
                self._add(address, "CustomerAddress",
                          address.customer_address_id, "is_default",
                          f"Customer already has default address {previous}")
            else:
                seen_defaults[address.customer_id] = address.customer_address_id

        # ------------------------------------------------------------------
        # Restaurants, menu items and riders
        # ------------------------------------------------------------------
        for r in batch:
            if isinstance(r, Restaurant):
                city = city_by_id.get(r.city_id)
                if city is None:
                    self._add(r, "Restaurant", r.restaurant_id, "city_id",
                              "City does not exist")
                elif r.country_code is not None and city.country_code != r.country_code:
                    self._add(r, "Restaurant", r.restaurant_id, "city_id",
                              "City belongs to a different country")
                if r.neighborhood_id is not None:
                    n = neighborhood_by_id.get(r.neighborhood_id)
                    if n is None or n.city_id != r.city_id:
                        self._add(r, "Restaurant", r.restaurant_id,
                                  "neighborhood_id",
                                  "Neighborhood must belong to restaurant city")
                if r.delivery_zone_id is not None:
                    z = zone_by_id.get(r.delivery_zone_id)
                    if z is None or z.city_id != r.city_id:
                        self._add(r, "Restaurant", r.restaurant_id,
                                  "delivery_zone_id",
                                  "Delivery zone must belong to restaurant city")
                if r.country_code is not None and r.country_code not in country_by_code:
                    self._add(r, "Restaurant", r.restaurant_id, "country_code",
                              "Country does not exist")
                if r.cuisine_type not in RESTAURANT_CUISINES:
                    self._add(r, "Restaurant", r.restaurant_id, "cuisine_type",
                              "Invalid cuisine type")
                if r.restaurant_status not in RESTAURANT_STATUSES:
                    self._add(r, "Restaurant", r.restaurant_id, "restaurant_status",
                              "Invalid restaurant status")
                if r.email is not None and not EMAIL_PATTERN.fullmatch(r.email):
                    self._add(r, "Restaurant", r.restaurant_id, "email",
                              "Invalid email format")
                if r.rating is not None and not ZERO <= r.rating <= Decimal("5"):
                    self._add(r, "Restaurant", r.restaurant_id, "rating",
                              "Must be between 0 and 5")
                if r.rating_count < 0:
                    self._add(r, "Restaurant", r.restaurant_id, "rating_count",
                              "Cannot be negative")
                if not ZERO <= r.commission_rate <= ONE:
                    self._add(r, "Restaurant", r.restaurant_id, "commission_rate",
                              "Must be between 0 and 1")
                if not r.restaurant_tier.strip():
                    self._add(r, "Restaurant", r.restaurant_id, "restaurant_tier",
                              "Cannot be blank")
                if r.min_order_amount < ZERO:
                    self._add(r, "Restaurant", r.restaurant_id, "min_order_amount",
                              "Cannot be negative")
                if r.avg_prep_time_minutes is not None and r.avg_prep_time_minutes <= 0:
                    self._add(r, "Restaurant", r.restaurant_id,
                              "avg_prep_time_minutes", "Must be positive")
                if not self._coordinates_valid(r.latitude, r.longitude):
                    self._add(r, "Restaurant", r.restaurant_id, "coordinates",
                              "Invalid latitude/longitude pair")

            elif isinstance(r, MenuItem):
                if r.restaurant_id not in restaurant_by_id:
                    self._add(r, "MenuItem", r.menu_item_id, "restaurant_id",
                              "Restaurant does not exist")
                if r.price < ZERO:
                    self._add(r, "MenuItem", r.menu_item_id, "price",
                              "Cannot be negative")
                if r.preparation_time_minutes is not None and r.preparation_time_minutes <= 0:
                    self._add(r, "MenuItem", r.menu_item_id,
                              "preparation_time_minutes", "Must be positive")
                if r.calories is not None and r.calories < 0:
                    self._add(r, "MenuItem", r.menu_item_id, "calories",
                              "Cannot be negative")

            elif isinstance(r, Rider):
                city = city_by_id.get(r.city_id)
                if city is None:
                    self._add(r, "Rider", r.rider_id, "city_id", "City does not exist")
                elif r.country_code is not None and city.country_code != r.country_code:
                    self._add(r, "Rider", r.rider_id, "city_id",
                              "City belongs to a different country")
                if r.delivery_zone_id is not None:
                    z = zone_by_id.get(r.delivery_zone_id)
                    if z is None or z.city_id != r.city_id:
                        self._add(r, "Rider", r.rider_id, "delivery_zone_id",
                                  "Delivery zone must belong to rider city")
                if r.country_code is not None and r.country_code not in country_by_code:
                    self._add(r, "Rider", r.rider_id, "country_code",
                              "Country does not exist")
                if r.vehicle_type not in RIDER_VEHICLES:
                    self._add(r, "Rider", r.rider_id, "vehicle_type",
                              "Invalid vehicle type")
                if r.rider_status not in RIDER_STATUSES:
                    self._add(r, "Rider", r.rider_id, "rider_status",
                              "Invalid rider status")
                if r.availability_status not in RIDER_AVAILABILITY:
                    self._add(r, "Rider", r.rider_id, "availability_status",
                              "Invalid availability status")
                if r.email is not None and not EMAIL_PATTERN.fullmatch(r.email):
                    self._add(r, "Rider", r.rider_id, "email", "Invalid email format")
                if r.rating is not None and not ZERO <= r.rating <= Decimal("5"):
                    self._add(r, "Rider", r.rider_id, "rating",
                              "Must be between 0 and 5")
                if r.date_of_birth is not None and not (
                    date(1900, 1, 1) <= r.date_of_birth <= self.as_of_date
                ):
                    self._add(r, "Rider", r.rider_id, "date_of_birth",
                              "Date outside allowed range")

        # ------------------------------------------------------------------
        # Market launches and pricing configuration
        # ------------------------------------------------------------------
        for r in batch:
            if isinstance(r, MarketLaunch):
                if r.city_id not in city_by_id:
                    self._add(r, "MarketLaunch", r.market_launch_id, "city_id",
                              "City does not exist")
                if r.launch_status not in MARKET_LAUNCH_STATUSES:
                    self._add(r, "MarketLaunch", r.market_launch_id,
                              "launch_status", "Invalid launch status")

            elif isinstance(r, TaxConfig):
                country = country_by_code.get(r.country_code)
                if country is None:
                    self._add(r, "TaxConfig", r.tax_config_id, "country_code",
                              "Country does not exist")
                if r.tax_type not in TAX_TYPES:
                    self._add(r, "TaxConfig", r.tax_config_id, "tax_type",
                              "Invalid tax type")
                if not ZERO <= r.tax_rate <= HUNDRED:
                    self._add(r, "TaxConfig", r.tax_config_id, "tax_rate",
                              "Must be between 0 and 100")
                if not CURRENCY_PATTERN.fullmatch(r.currency):
                    self._add(r, "TaxConfig", r.tax_config_id, "currency",
                              "Must contain three uppercase letters")
                if country is not None and r.currency != country.default_currency:
                    self._add(r, "TaxConfig", r.tax_config_id, "currency",
                              "Does not match country's default currency")
                if not r.tax_name.strip():
                    self._add(r, "TaxConfig", r.tax_config_id, "tax_name",
                              "Cannot be blank")
                if not self._period_valid(r.effective_from, r.effective_to):
                    self._add(r, "TaxConfig", r.tax_config_id, "effective_to",
                              "Must be later than effective_from")

            elif isinstance(r, DeliveryFeeConfig):
                zone = zone_by_id.get(r.delivery_zone_id)
                if zone is None:
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "delivery_zone_id", "Delivery zone does not exist")
                if not CURRENCY_PATTERN.fullmatch(r.currency):
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "currency", "Must contain three uppercase letters")
                for field in ("base_fee", "per_km_fee"):
                    if getattr(r, field) < ZERO:
                        self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                                  field, "Cannot be negative")
                # minimum_fee is nullable in PostgreSQL; tolerate None.
                if r.minimum_fee is not None and r.minimum_fee < ZERO:
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "minimum_fee", "Cannot be negative")
                if r.maximum_fee is not None and r.maximum_fee < ZERO:
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "maximum_fee", "Cannot be negative")
                if (
                    r.minimum_fee is not None
                    and r.maximum_fee is not None
                    and r.minimum_fee > r.maximum_fee
                ):
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "minimum_fee/maximum_fee",
                              "Minimum fee exceeds maximum fee")
                if r.min_distance_km is not None and r.min_distance_km < ZERO:
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "min_distance_km", "Cannot be negative")
                if r.max_distance_km is not None and r.max_distance_km <= ZERO:
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "max_distance_km", "Must be positive")
                if (
                    r.min_distance_km is not None
                    and r.max_distance_km is not None
                    and r.min_distance_km >= r.max_distance_km
                ):
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "min_distance_km/max_distance_km",
                              "Minimum distance must be below maximum distance")
                if not self._period_valid(r.effective_from, r.effective_to):
                    self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                              "effective_to", "Must be later than effective_from")
                if zone is not None:
                    city = city_by_id.get(zone.city_id)
                    country = country_by_code.get(city.country_code) if city else None
                    if country is not None and r.currency != country.default_currency:
                        self._add(r, "DeliveryFeeConfig", r.delivery_fee_config_id,
                                  "currency", "Does not match zone market currency")

            elif isinstance(r, RestaurantCommissionConfig):
                country = country_by_code.get(r.country_code)
                if country is None:
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "country_code",
                              "Country does not exist")
                if not r.restaurant_tier.strip():
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "restaurant_tier",
                              "Cannot be blank")
                if not ZERO <= r.commission_rate <= HUNDRED:
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "commission_rate",
                              "Must be between 0 and 100")
                if not CURRENCY_PATTERN.fullmatch(r.currency):
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "currency",
                              "Must contain three uppercase letters")
                if country is not None and r.currency != country.default_currency:
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "currency",
                              "Does not match country's default currency")
                if not self._period_valid(r.effective_from, r.effective_to):
                    self._add(r, "RestaurantCommissionConfig",
                              r.restaurant_commission_config_id, "effective_to",
                              "Must be later than effective_from")

            elif isinstance(r, ServiceChargeConfig):
                if r.charge_type not in SERVICE_CHARGE_TYPES:
                    self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                              "charge_type", "Must be percentage or flat")
                if r.percentage_rate is not None and not ZERO <= r.percentage_rate <= ONE:
                    self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                              "percentage_rate", "Must be between 0 and 1")
                for field in ("flat_amount", "min_amount", "max_amount"):
                    value = getattr(r, field)
                    if value is not None and value < ZERO:
                        self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                                  field, "Cannot be negative")
                if (
                    r.min_amount is not None and r.max_amount is not None
                    and r.min_amount > r.max_amount
                ):
                    self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                              "min_amount/max_amount", "Minimum exceeds maximum")
                if r.charge_type == "percentage":
                    if r.percentage_rate is None or r.flat_amount is not None:
                        self._add(r, "ServiceChargeConfig",
                                  r.service_charge_config_id, "percentage_rate/flat_amount",
                                  "Percentage charge requires percentage_rate and NULL flat_amount")
                elif r.charge_type == "flat":
                    if r.flat_amount is None or r.percentage_rate is not None:
                        self._add(r, "ServiceChargeConfig",
                                  r.service_charge_config_id, "flat_amount/percentage_rate",
                                  "Flat charge requires flat_amount and NULL percentage_rate")
                if not self._period_valid(r.effective_from, r.effective_to):
                    self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                              "effective_to", "Must be later than effective_from")
                if r.country_code is not None:
                    country = country_by_code.get(r.country_code)
                    if country is None:
                        self._add(r, "ServiceChargeConfig",
                                  r.service_charge_config_id, "country_code",
                                  "Country does not exist")
                    elif r.currency != country.default_currency:
                        self._add(r, "ServiceChargeConfig",
                                  r.service_charge_config_id, "currency",
                                  "Does not match country's default currency")
                if not CURRENCY_PATTERN.fullmatch(r.currency):
                    self._add(r, "ServiceChargeConfig", r.service_charge_config_id,
                              "currency", "Must contain three uppercase letters")

        # Detect overlapping active periods. Intervals use
        # [effective_from, effective_to); None means open-ended. Only run when
        # the batch brings new configurations of that type.
        if by_type.get(ServiceChargeConfig):
            self._check_period_overlaps(
                [c for c in everything(ServiceChargeConfig) if c.is_active],
                lambda c: (c.country_code, c.currency, c.name),
                "ServiceChargeConfig",
                "service_charge_config_id",
            )
        if by_type.get(TaxConfig):
            self._check_period_overlaps(
                [c for c in everything(TaxConfig) if c.is_active],
                lambda c: (c.country_code, c.tax_type, c.tax_name, c.currency),
                "TaxConfig",
                "tax_config_id",
            )
        if by_type.get(RestaurantCommissionConfig):
            self._check_period_overlaps(
                [c for c in everything(RestaurantCommissionConfig) if c.is_active],
                lambda c: (c.country_code, c.restaurant_tier, c.currency),
                "RestaurantCommissionConfig",
                "restaurant_commission_config_id",
            )
        if by_type.get(DeliveryFeeConfig):
            self._check_delivery_fee_overlaps(
                [c for c in everything(DeliveryFeeConfig) if c.is_active]
            )

        # ------------------------------------------------------------------
        # Orders and immutable-at-order-time pricing/address snapshots
        # ------------------------------------------------------------------
        for r in by_type.get(Order, ()):
            customer = customer_by_id.get(r.customer_id)
            restaurant = restaurant_by_id.get(r.restaurant_id)
            if customer is None:
                self._add(r, "Order", r.order_id, "customer_id",
                          "Customer does not exist")
            if restaurant is None:
                self._add(r, "Order", r.order_id, "restaurant_id",
                          "Restaurant does not exist")
            if r.order_status not in ORDER_STATUSES:
                self._add(r, "Order", r.order_id, "order_status",
                          "Invalid order status")
            if r.order_channel is not None and r.order_channel not in ORDER_CHANNELS:
                self._add(r, "Order", r.order_id, "order_channel",
                          "Invalid order channel")
            if r.is_scheduled != (r.scheduled_for is not None):
                self._add(r, "Order", r.order_id, "is_scheduled",
                          "Must agree with scheduled_for")
            if r.scheduled_for is not None and r.scheduled_for < r.ordered_at:
                self._add(r, "Order", r.order_id, "scheduled_for",
                          "Cannot precede ordered_at")

            money_fields = (
                "subtotal", "delivery_fee", "service_charge", "vat_amount",
                "discount_amount", "total_amount", "vendor_commission_amount",
            )
            for field in money_fields:
                if getattr(r, field) < ZERO:
                    self._add(r, "Order", r.order_id, field, "Cannot be negative")

            expected_total = (
                r.subtotal + r.delivery_fee + r.service_charge
                + r.vat_amount - r.discount_amount
            )
            if r.total_amount != expected_total:
                self._add(r, "Order", r.order_id, "total_amount",
                          f"Must equal pricing formula result {expected_total}")

            if r.service_charge_rate is not None and not ZERO <= r.service_charge_rate <= ONE:
                self._add(r, "Order", r.order_id, "service_charge_rate",
                          "Must be between 0 and 1")
            if r.tax_rate is not None and not ZERO <= r.tax_rate <= HUNDRED:
                self._add(r, "Order", r.order_id, "tax_rate",
                          "Must be between 0 and 100")
            if r.commission_rate is not None and not ZERO <= r.commission_rate <= HUNDRED:
                self._add(r, "Order", r.order_id, "commission_rate",
                          "Must be between 0 and 100")

            if not self._coordinates_valid(r.delivery_latitude, r.delivery_longitude):
                self._add(r, "Order", r.order_id, "delivery_coordinates",
                          "Invalid latitude/longitude pair")
            if not r.delivery_address.strip():
                self._add(r, "Order", r.order_id, "delivery_address",
                          "Cannot be blank")

            if r.country_code is not None:
                country = country_by_code.get(r.country_code)
                if country is None:
                    self._add(r, "Order", r.order_id, "country_code",
                              "Country does not exist")
                elif country.default_currency != r.currency:
                    self._add(r, "Order", r.order_id, "currency",
                              "Does not match order market currency")

            if customer is not None and restaurant is not None:
                if (
                    customer.country_code is not None
                    and restaurant.country_code is not None
                    and customer.country_code != restaurant.country_code
                ):
                    self._add(r, "Order", r.order_id, "country_code",
                              "Customer and restaurant markets differ")
                if r.country_code is not None:
                    for code, label in (
                        (customer.country_code, "customer"),
                        (restaurant.country_code, "restaurant"),
                    ):
                        if code is not None and code != r.country_code:
                            self._add(r, "Order", r.order_id, "country_code",
                                      f"Order market differs from {label} market")

            if r.delivery_city_id is not None:
                city = city_by_id.get(r.delivery_city_id)
                if city is None:
                    self._add(r, "Order", r.order_id, "delivery_city_id",
                              "City does not exist")
                elif r.country_code is not None and city.country_code != r.country_code:
                    self._add(r, "Order", r.order_id, "delivery_city_id",
                              "Delivery city belongs to a different country")
            if r.delivery_neighborhood_id is not None:
                n = neighborhood_by_id.get(r.delivery_neighborhood_id)
                if n is None or r.delivery_city_id is None or n.city_id != r.delivery_city_id:
                    self._add(r, "Order", r.order_id, "delivery_neighborhood_id",
                              "Neighborhood must belong to delivery city")
            if r.delivery_zone_id is not None:
                z = zone_by_id.get(r.delivery_zone_id)
                if z is None or r.delivery_city_id is None or z.city_id != r.delivery_city_id:
                    self._add(r, "Order", r.order_id, "delivery_zone_id",
                              "Delivery zone must belong to delivery city")

            if r.delivery_address_id is not None:
                address = address_by_id.get(r.delivery_address_id)
                if address is None:
                    self._add(r, "Order", r.order_id, "delivery_address_id",
                              "Saved address does not exist")
                elif address.customer_id != r.customer_id:
                    self._add(r, "Order", r.order_id, "delivery_address_id",
                              "Saved address belongs to a different customer")
                # Do not compare current address fields to the order snapshot:
                # saved addresses can change after the order was placed.

            self._validate_service_snapshot(r, service_by_id.get(r.service_charge_config_id))
            self._validate_tax_snapshot(r, tax_by_id.get(r.tax_config_id))
            self._validate_fee_snapshot(r, fee_by_id.get(r.delivery_fee_config_id))
            self._validate_commission_snapshot(
                r, commission_by_id.get(r.restaurant_commission_config_id),
                restaurant,
            )

            # Lifecycle timestamps must be monotonic where present.
            lifecycle = [
                r.ordered_at, r.accepted_at, r.ready_at, r.completed_at,
            ]
            present = [t for t in lifecycle if t is not None]
            if any(later < earlier for earlier, later in zip(present, present[1:])):
                self._add(r, "Order", r.order_id, "lifecycle_timestamps",
                          "Order timestamps are out of sequence")
            if (r.order_status == "cancelled") != (r.cancelled_at is not None):
                self._add(r, "Order", r.order_id, "cancelled_at",
                          "Must agree with cancelled status")
            if r.cancelled_at is not None and r.cancelled_at < r.ordered_at:
                self._add(r, "Order", r.order_id, "cancelled_at",
                          "Cannot precede ordered_at")
            if r.cancelled_by is not None and r.cancelled_by not in CANCELLED_BY:
                self._add(r, "Order", r.order_id, "cancelled_by",
                          "Invalid cancellation actor")
            if r.cancelled_at is None and r.cancellation_reason is not None:
                self._add(r, "Order", r.order_id, "cancellation_reason",
                          "Cannot be set when order is not cancelled")

        # ------------------------------------------------------------------
        # Order items -- line calculations always; group reconciliation only
        # for order IDs explicitly finalized by the caller.
        # ------------------------------------------------------------------
        items_by_order: dict[int, list[OrderItem]] = defaultdict(list)
        for r in by_type.get(OrderItem, ()):
            order = order_by_id.get(r.order_id)
            menu_item = menu_item_by_id.get(r.menu_item_id)
            if order is None:
                self._add(r, "OrderItem", r.order_item_id, "order_id",
                          "Order does not exist")
            if menu_item is None:
                self._add(r, "OrderItem", r.order_item_id, "menu_item_id",
                          "Menu item does not exist")
            if r.quantity <= 0:
                self._add(r, "OrderItem", r.order_item_id, "quantity",
                          "Must be greater than zero")
            if r.unit_price < ZERO:
                self._add(r, "OrderItem", r.order_item_id, "unit_price",
                          "Cannot be negative")
            if r.subtotal != self._money(r.unit_price * r.quantity):
                self._add(r, "OrderItem", r.order_item_id, "subtotal",
                          "Must equal quantity multiplied by unit_price")
            if not ZERO <= r.discount_amount <= r.subtotal:
                self._add(r, "OrderItem", r.order_item_id, "discount_amount",
                          "Must be between zero and subtotal")
            if r.total_amount != r.subtotal - r.discount_amount:
                self._add(r, "OrderItem", r.order_item_id, "total_amount",
                          "Must equal subtotal minus discount")
            if order is not None and menu_item is not None:
                if menu_item.restaurant_id != order.restaurant_id:
                    self._add(r, "OrderItem", r.order_item_id, "menu_item_id",
                              "Menu item does not belong to order restaurant")
            items_by_order[r.order_id].append(r)

        for order_id in finalize_ids:
            order = order_by_id.get(order_id)
            if order is None:
                continue
            items = items_by_order.get(order_id, [])
            if not items:
                self._add(order, "Order", order_id, "order_items",
                          "Finalized order has no order items")
                continue
            item_subtotal = sum((i.subtotal for i in items), ZERO)
            item_discounts = sum((i.discount_amount for i in items), ZERO)
            if item_subtotal != order.subtotal:
                self._add(order, "Order", order_id, "subtotal",
                          "Does not equal sum of finalized order item subtotals")
            if order.discount_amount < item_discounts:
                self._add(order, "Order", order_id, "discount_amount",
                          "Cannot be less than item-level discounts")

        # ------------------------------------------------------------------
        # Payments
        # ------------------------------------------------------------------
        attempts_by_order: dict[int, list[Payment]] = defaultdict(list)
        for r in by_type.get(Payment, ()):
            order = order_by_id.get(r.order_id)
            if order is None:
                self._add(r, "Payment", r.payment_id, "order_id",
                          "Order does not exist")
            if r.payment_attempt_number <= 0:
                self._add(r, "Payment", r.payment_id, "payment_attempt_number",
                          "Must be positive")
            if r.payment_method not in PAYMENT_METHODS:
                self._add(r, "Payment", r.payment_id, "payment_method",
                          "Invalid payment method")
            if r.payment_status not in PAYMENT_STATUSES:
                self._add(r, "Payment", r.payment_id, "payment_status",
                          "Invalid payment status")
            if r.amount < ZERO:
                self._add(r, "Payment", r.payment_id, "amount",
                          "Cannot be negative")
            if not ZERO <= r.refunded_amount <= r.amount:
                self._add(r, "Payment", r.payment_id, "refunded_amount",
                          "Must be between zero and amount")
            if r.payment_status in {"successful", "refunded", "partially_refunded"} and r.paid_at is None:
                self._add(r, "Payment", r.payment_id, "paid_at",
                          "Required for successful or refunded payments")
            if r.payment_status == "refunded" and r.refunded_amount != r.amount:
                self._add(r, "Payment", r.payment_id, "refunded_amount",
                          "Full refund must equal payment amount")
            elif r.payment_status == "partially_refunded" and not ZERO < r.refunded_amount < r.amount:
                self._add(r, "Payment", r.payment_id, "refunded_amount",
                          "Invalid partial refund amount")
            elif r.payment_status not in {"refunded", "partially_refunded"} and r.refunded_amount != ZERO:
                self._add(r, "Payment", r.payment_id, "refunded_amount",
                          "Must be zero unless payment is refunded")
            if (r.refunded_amount > ZERO) != (r.refunded_at is not None):
                self._add(r, "Payment", r.payment_id, "refunded_at",
                          "Must agree with refunded amount")
            if r.paid_at is not None and r.refunded_at is not None and r.refunded_at < r.paid_at:
                self._add(r, "Payment", r.payment_id, "refunded_at",
                          "Cannot precede paid_at")
            if r.failure_reason is not None and r.payment_status != "failed":
                self._add(r, "Payment", r.payment_id, "failure_reason",
                          "Only valid for failed payments")
            if order is not None and r.currency != order.currency:
                self._add(r, "Payment", r.payment_id, "currency",
                          "Does not match order currency")
            attempts_by_order[r.order_id].append(r)

        for order_id, attempts in attempts_by_order.items():
            numbers = sorted(p.payment_attempt_number for p in attempts)
            # Sequential numbering is checked only when the batch contains more
            # than one attempt for the order; later retry batches stay valid.
            if len(numbers) > 1 and numbers != list(range(1, max(numbers) + 1)):
                self._add(attempts[0], "Payment", attempts[0].payment_id,
                          "payment_attempt_number",
                          "Attempts in this batch are not sequential from 1")
            captures = [
                p for p in attempts
                if p.payment_status in {"successful", "partially_refunded"}
            ]
            if len(captures) > 1:
                self._add(attempts[0], "Payment", attempts[0].payment_id,
                          "payment_status",
                          "Multiple captured payments exist in this batch")

        # ------------------------------------------------------------------
        # Deliveries
        # ------------------------------------------------------------------
        for r in by_type.get(Delivery, ()):
            order = order_by_id.get(r.order_id)
            if order is None:
                self._add(r, "Delivery", r.delivery_id, "order_id",
                          "Order does not exist")
            rider = rider_by_id.get(r.rider_id) if r.rider_id is not None else None
            if r.rider_id is not None and rider is None:
                self._add(r, "Delivery", r.delivery_id, "rider_id",
                          "Rider does not exist")
            if r.distance_km is not None and r.distance_km < ZERO:
                self._add(r, "Delivery", r.delivery_id, "distance_km",
                          "Cannot be negative")
            if r.delivery_status not in DELIVERY_STATUSES:
                self._add(r, "Delivery", r.delivery_id, "delivery_status",
                          "Invalid delivery status")
            if r.failure_reason is not None and r.delivery_status != "failed":
                self._add(r, "Delivery", r.delivery_id, "failure_reason",
                          "Only valid for failed deliveries")
            timeline = [
                r.assigned_at, r.arrived_at_pickup_at, r.pickup_at, r.delivered_at,
            ]
            present = [t for t in timeline if t is not None]
            if any(later < earlier for earlier, later in zip(present, present[1:])):
                self._add(r, "Delivery", r.delivery_id, "timeline",
                          "Delivery timestamps are out of sequence")
            if r.delivery_status in {"assigned", "picked_up", "in_transit", "delivered"}:
                if r.rider_id is None or r.assigned_at is None:
                    self._add(r, "Delivery", r.delivery_id, "rider_id/assigned_at",
                              "Required for assigned or later statuses")
            if r.delivery_status in {"picked_up", "in_transit", "delivered"} and r.pickup_at is None:
                self._add(r, "Delivery", r.delivery_id, "pickup_at",
                          "Required for picked-up or later statuses")
            if (r.delivery_status == "delivered") != (r.delivered_at is not None):
                self._add(r, "Delivery", r.delivery_id, "delivered_at",
                          "Must agree with delivered status")
            if order is not None and rider is not None:
                restaurant = restaurant_by_id.get(order.restaurant_id)
                if (
                    restaurant is not None
                    and rider.country_code is not None
                    and restaurant.country_code is not None
                    and rider.country_code != restaurant.country_code
                ):
                    self._add(r, "Delivery", r.delivery_id, "rider_id",
                              "Rider and restaurant markets differ")

        # ------------------------------------------------------------------
        # Reviews
        # ------------------------------------------------------------------
        for r in by_type.get(Review, ()):
            order = order_by_id.get(r.order_id)
            if order is None:
                self._add(r, "Review", r.review_id, "order_id",
                          "Order does not exist")
            if r.customer_id not in customer_by_id:
                self._add(r, "Review", r.review_id, "customer_id",
                          "Customer does not exist")
            if r.review_type not in REVIEW_TYPES:
                self._add(r, "Review", r.review_id, "review_type",
                          "Invalid review type")
            if not 1 <= r.rating <= 5:
                self._add(r, "Review", r.review_id, "rating",
                          "Must be between 1 and 5")
            if r.review_type == "restaurant":
                if r.restaurant_id is None or r.rider_id is not None:
                    self._add(r, "Review", r.review_id, "review_target",
                              "Restaurant review requires only restaurant_id")
                if r.restaurant_id not in restaurant_by_id:
                    self._add(r, "Review", r.review_id, "restaurant_id",
                              "Restaurant does not exist")
                if order is not None and r.restaurant_id != order.restaurant_id:
                    self._add(r, "Review", r.review_id, "restaurant_id",
                              "Does not match the order restaurant")
            elif r.review_type == "rider":
                if r.rider_id is None or r.restaurant_id is not None:
                    self._add(r, "Review", r.review_id, "review_target",
                              "Rider review requires only rider_id")
                if r.rider_id not in rider_by_id:
                    self._add(r, "Review", r.review_id, "rider_id",
                              "Rider does not exist")
                delivery = delivery_by_order.get(r.order_id)
                if delivery is None or delivery.rider_id != r.rider_id:
                    self._add(r, "Review", r.review_id, "rider_id",
                              "Rider was not assigned to this order")
                elif delivery.delivery_status != "delivered":
                    self._add(r, "Review", r.review_id, "rider_id",
                              "Rider review requires a delivered delivery")
            if order is not None:
                if r.customer_id != order.customer_id:
                    self._add(r, "Review", r.review_id, "customer_id",
                              "Customer did not place this order")
                if order.order_status not in {"delivered", "refunded"}:
                    self._add(r, "Review", r.review_id, "order_status",
                              "Review requires a completed order")
                if order.completed_at is not None and r.review_at < order.completed_at:
                    self._add(r, "Review", r.review_id, "review_at",
                              "Cannot precede order completion")

        # Result and registration.
        if self.issues:
            if raise_on_error:
                raise DataValidationError(self.issues)
            return self.issues

        if register:
            self.context.add_records(batch)
        return self.issues

    def _check_period_overlaps(
        self,
        configs: list,
        scope_key,
        record_type: str,
        id_field: str,
    ) -> None:
        """Detect any overlap, including nested intervals and open-ended ends."""
        grouped: dict[tuple, list] = defaultdict(list)
        for config in configs:
            grouped[scope_key(config)].append(config)

        for scope, rows in grouped.items():
            rows.sort(key=lambda c: c.effective_from)
            furthest_end: datetime | None = None
            has_open_end = False
            for current in rows:
                if has_open_end or (
                    furthest_end is not None
                    and current.effective_from < furthest_end
                ):
                    self._add(
                        current, record_type, getattr(current, id_field),
                        "effective_from",
                        f"Overlapping active configuration period for {scope}",
                    )
                end = current.effective_to
                if end is None:
                    has_open_end = True
                elif not has_open_end and (furthest_end is None or end > furthest_end):
                    furthest_end = end

    def _check_delivery_fee_overlaps(self, configs: list[DeliveryFeeConfig]) -> None:
        """Detect simultaneous effective-time and distance-band overlap."""
        grouped: dict[tuple, list[DeliveryFeeConfig]] = defaultdict(list)
        for config in configs:
            grouped[(config.delivery_zone_id, config.currency)].append(config)

        for rows in grouped.values():
            for i, left in enumerate(rows):
                left_min = left.min_distance_km if left.min_distance_km is not None else ZERO
                left_max = left.max_distance_km
                for right in rows[i + 1:]:
                    right_min = right.min_distance_km if right.min_distance_km is not None else ZERO
                    right_max = right.max_distance_km
                    distance_overlap = (
                        (left_max is None or right_min < left_max)
                        and (right_max is None or left_min < right_max)
                    )
                    time_overlap = (
                        (left.effective_to is None or right.effective_from < left.effective_to)
                        and (right.effective_to is None or left.effective_from < right.effective_to)
                    )
                    if distance_overlap and time_overlap:
                        self._add(
                            right, "DeliveryFeeConfig", right.delivery_fee_config_id,
                            "effective_from/distance_band",
                            "Overlaps another active fee configuration for this zone and distance band",
                        )

    def _validate_service_snapshot(
        self, order: Order, config: ServiceChargeConfig | None
    ) -> None:
        if config is None:
            if order.service_charge > ZERO or order.service_charge_rate is not None:
                self._add(order, "Order", order.order_id,
                          "service_charge_config_id",
                          "Service-charge snapshot exists without a configuration")
            return
        if not self._effective_at(config, order.ordered_at):
            self._add(order, "Order", order.order_id, "service_charge_config_id",
                      "Configuration was not effective at order time")
        if order.currency != config.currency:
            self._add(order, "Order", order.order_id, "currency",
                      "Does not match service-charge configuration")
        if (
            order.country_code is not None and config.country_code is not None
            and order.country_code != config.country_code
        ):
            self._add(order, "Order", order.order_id, "country_code",
                      "Does not match service-charge configuration")
        if config.charge_type == "percentage":
            if order.service_charge_rate != config.percentage_rate:
                self._add(order, "Order", order.order_id, "service_charge_rate",
                          "Does not match configured percentage rate")
            raw = order.subtotal * (config.percentage_rate or ZERO)
        else:
            if order.service_charge_rate is not None:
                self._add(order, "Order", order.order_id, "service_charge_rate",
                          "Must be NULL for flat service charges")
            raw = config.flat_amount or ZERO
        expected = raw
        if config.min_amount is not None:
            expected = max(expected, config.min_amount)
        if config.max_amount is not None:
            expected = min(expected, config.max_amount)
        expected = self._money(expected)
        if order.service_charge != expected:
            self._add(order, "Order", order.order_id, "service_charge",
                      f"Expected {expected}, received {order.service_charge}")

    def _validate_tax_snapshot(self, order: Order, config: TaxConfig | None) -> None:
        if order.tax_config_id is None:
            if order.tax_rate is not None:
                self._add(order, "Order", order.order_id, "tax_rate",
                          "Cannot be set without tax_config_id")
            return
        if config is None:
            self._add(order, "Order", order.order_id, "tax_config_id",
                      "Tax configuration does not exist")
            return
        if not self._effective_at(config, order.ordered_at):
            self._add(order, "Order", order.order_id, "tax_config_id",
                      "Configuration was not effective at order time")
        if order.tax_rate != config.tax_rate:
            self._add(order, "Order", order.order_id, "tax_rate",
                      "Does not match configured tax rate")
        if order.currency != config.currency:
            self._add(order, "Order", order.order_id, "currency",
                      "Does not match tax configuration")
        if order.country_code != config.country_code:
            self._add(order, "Order", order.order_id, "country_code",
                      "Does not match tax configuration")

    def _validate_fee_snapshot(
        self, order: Order, config: DeliveryFeeConfig | None
    ) -> None:
        if order.delivery_fee_config_id is None:
            return
        if config is None:
            self._add(order, "Order", order.order_id, "delivery_fee_config_id",
                      "Delivery-fee configuration does not exist")
            return
        if not self._effective_at(config, order.ordered_at):
            self._add(order, "Order", order.order_id, "delivery_fee_config_id",
                      "Configuration was not effective at order time")
        if order.currency != config.currency:
            self._add(order, "Order", order.order_id, "currency",
                      "Does not match delivery-fee configuration")
        if order.delivery_zone_id != config.delivery_zone_id:
            self._add(order, "Order", order.order_id, "delivery_zone_id",
                      "Does not match delivery-fee configuration zone")

    def _validate_commission_snapshot(
        self,
        order: Order,
        config: RestaurantCommissionConfig | None,
        restaurant: Restaurant | None,
    ) -> None:
        if order.restaurant_commission_config_id is None:
            if order.commission_rate is not None:
                self._add(order, "Order", order.order_id, "commission_rate",
                          "Cannot be set without commission configuration")
            return
        if config is None:
            self._add(order, "Order", order.order_id,
                      "restaurant_commission_config_id",
                      "Commission configuration does not exist")
            return
        if not self._effective_at(config, order.ordered_at):
            self._add(order, "Order", order.order_id,
                      "restaurant_commission_config_id",
                      "Configuration was not effective at order time")
        if order.commission_rate != config.commission_rate:
            self._add(order, "Order", order.order_id, "commission_rate",
                      "Does not match configured commission rate")
        if order.currency != config.currency:
            self._add(order, "Order", order.order_id, "currency",
                      "Does not match commission configuration")
        if order.country_code != config.country_code:
            self._add(order, "Order", order.order_id, "country_code",
                      "Does not match commission configuration")
        if restaurant is not None and restaurant.restaurant_tier != config.restaurant_tier:
            self._add(order, "Order", order.order_id,
                      "restaurant_commission_config_id",
                      "Commission tier does not match restaurant tier")


# =============================================================================
# Convenience API
# =============================================================================

def validate_records(
    records: Iterable[GeneratedRecord],
    *,
    context: ValidationContext | None = None,
    as_of_date: date | None = None,
    finalize_order_ids: Iterable[int] | None = None,
) -> None:
    """Validate a collection and raise DataValidationError on failure."""
    DataValidator(context=context, as_of_date=as_of_date).validate(
        records,
        raise_on_error=True,
        finalize_order_ids=finalize_order_ids,
    )