"""Generate synthetic reference, geography, and market configuration data.

Generation order:
1. Countries
2. Cities
3. Delivery zones
4. Neighborhoods
5. Market launches
6. Tax configurations
7. Delivery fee configurations
8. Restaurant commission configurations
9. Service charge configurations

Link chain (validated by ``validate_reference_data``):

    Country -> City -> DeliveryZone -> Neighborhood
                 \\-> MarketLaunch
    Country -> TaxConfig / RestaurantCommissionConfig / ServiceChargeConfig
    DeliveryZone -> DeliveryFeeConfig (currency from the zone's country)

Market definitions are synthetic simulation assumptions. They do not
represent verified Chowdeck operating locations.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from chowdeck_intelligent_platform.data_generation.config import (
    GenerationConfig,
)
from chowdeck_intelligent_platform.data_generation.models import (
    City,
    Country,
    DeliveryFeeConfig,
    DeliveryZone,
    MarketLaunch,
    Neighborhood,
    RestaurantCommissionConfig,
    ServiceChargeConfig,
    TaxConfig,
)
from chowdeck_intelligent_platform.data_generation.state import (
    GenerationState,
)


# =============================================================================
# CONSTANTS
# =============================================================================

REFERENCE_DATA_STEP = "reference_data"

CENT = Decimal("0.01")
COORDINATE_PRECISION = Decimal("0.000001")

# Rates are fractions: 0.075 = 7.5%.
# All monetary amounts are synthetic, in the market's default currency.

EFFECTIVE_END = None

# If the simulation window is shorter than the full launch schedule,
# launch offsets are compressed to fit inside this share of the window.
LAUNCH_WINDOW_SHARE = 0.80
LAUNCH_SCHEDULE_BUFFER_DAYS = 90

DEFAULT_COMMISSION_RATES: tuple[tuple[str, Decimal], ...] = (
    ("standard", Decimal("0.15")),
    ("premium", Decimal("0.18")),
    ("enterprise", Decimal("0.12")),
)


# =============================================================================
# INTERNAL MARKET DEFINITIONS
# =============================================================================

@dataclass(frozen=True, slots=True)
class NeighborhoodDefinition:
    name: str
    latitude_offset: Decimal
    longitude_offset: Decimal


@dataclass(frozen=True, slots=True)
class DeliveryZoneDefinition:
    code: str
    name: str
    latitude_offset: Decimal
    longitude_offset: Decimal
    coverage_radius_km: Decimal
    neighborhoods: tuple[NeighborhoodDefinition, ...]


@dataclass(frozen=True, slots=True)
class CityDefinition:
    name: str
    state_region: str
    timezone: str
    latitude: Decimal
    longitude: Decimal
    launch_offset_days: int
    zones: tuple[DeliveryZoneDefinition, ...]


@dataclass(frozen=True, slots=True)
class MarketDefinition:
    country_code: str
    country_name: str
    currency: str
    tax_name: str
    tax_rate: Decimal
    service_charge_rate: Decimal
    service_charge_flat_amount: Decimal
    delivery_base_fee: Decimal
    delivery_per_km_fee: Decimal
    delivery_minimum_fee: Decimal
    delivery_maximum_fee: Decimal
    commission_rates: tuple[tuple[str, Decimal], ...]
    cities: tuple[CityDefinition, ...]


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """All generated reference and market configuration records."""

    countries: list[Country]
    cities: list[City]
    delivery_zones: list[DeliveryZone]
    neighborhoods: list[Neighborhood]
    market_launches: list[MarketLaunch]
    tax_configs: list[TaxConfig]
    delivery_fee_configs: list[DeliveryFeeConfig]
    restaurant_commission_configs: list[RestaurantCommissionConfig]
    service_charge_configs: list[ServiceChargeConfig]

    @property
    def all_records(self) -> list:
        """Return all reference records in dependency order."""
        return [
            *self.countries,
            *self.cities,
            *self.delivery_zones,
            *self.neighborhoods,
            *self.market_launches,
            *self.tax_configs,
            *self.delivery_fee_configs,
            *self.restaurant_commission_configs,
            *self.service_charge_configs,
        ]

    def summary(self) -> dict[str, int]:
        """Return generated record counts."""
        return {
            "countries": len(self.countries),
            "cities": len(self.cities),
            "delivery_zones": len(self.delivery_zones),
            "neighborhoods": len(self.neighborhoods),
            "market_launches": len(self.market_launches),
            "tax_configs": len(self.tax_configs),
            "delivery_fee_configs": len(self.delivery_fee_configs),
            "restaurant_commission_configs": len(
                self.restaurant_commission_configs
            ),
            "service_charge_configs": len(self.service_charge_configs),
            "total": len(self.all_records),
        }


# =============================================================================
# SYNTHETIC MARKET DATA
# =============================================================================

def _neighborhoods(
    names: Sequence[str],
) -> tuple[NeighborhoodDefinition, ...]:
    """Create deterministic neighborhood offsets around a zone center."""

    offsets = (
        (Decimal("0.004"), Decimal("0.003")),
        (Decimal("-0.003"), Decimal("0.004")),
        (Decimal("0.002"), Decimal("-0.005")),
        (Decimal("-0.005"), Decimal("-0.002")),
    )

    return tuple(
        NeighborhoodDefinition(
            name=name,
            latitude_offset=offsets[index % len(offsets)][0],
            longitude_offset=offsets[index % len(offsets)][1],
        )
        for index, name in enumerate(names)
    )


def _zones(
    definitions: Sequence[
        tuple[str, str, Decimal, Decimal, Decimal, tuple[str, ...]]
    ],
) -> tuple[DeliveryZoneDefinition, ...]:
    """Build delivery-zone definitions."""

    return tuple(
        DeliveryZoneDefinition(
            code=code,
            name=name,
            latitude_offset=latitude_offset,
            longitude_offset=longitude_offset,
            coverage_radius_km=radius,
            neighborhoods=_neighborhoods(neighborhood_names),
        )
        for (
            code,
            name,
            latitude_offset,
            longitude_offset,
            radius,
            neighborhood_names,
        ) in definitions
    )


def _d(value: str) -> Decimal:
    return Decimal(value)


MARKETS: tuple[MarketDefinition, ...] = (
    MarketDefinition(
        country_code="NG",
        country_name="Nigeria",
        currency="NGN",
        tax_name="Value Added Tax",
        tax_rate=_d("0.075"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("100.00"),
        delivery_base_fee=_d("500.00"),
        delivery_per_km_fee=_d("100.00"),
        delivery_minimum_fee=_d("500.00"),
        delivery_maximum_fee=_d("5000.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Lagos",
                state_region="Lagos State",
                timezone="Africa/Lagos",
                latitude=_d("6.524400"),
                longitude=_d("3.379200"),
                launch_offset_days=0,
                zones=_zones(
                    (
                        ("LAG-01", "Lagos Island", _d("0.01"), _d("0.01"),
                         _d("6.0"), ("Victoria Island", "Ikoyi", "Lagos Island")),
                        ("LAG-02", "Lekki Axis", _d("-0.03"), _d("0.08"),
                         _d("8.0"), ("Lekki Phase 1", "Ajah", "Chevron")),
                        ("LAG-03", "Mainland", _d("0.04"), _d("-0.05"),
                         _d("9.0"), ("Ikeja", "Yaba", "Surulere")),
                    )
                ),
            ),
            CityDefinition(
                name="Abuja",
                state_region="Federal Capital Territory",
                timezone="Africa/Lagos",
                latitude=_d("9.076500"),
                longitude=_d("7.398600"),
                launch_offset_days=240,
                zones=_zones(
                    (
                        ("ABJ-01", "Central Abuja", _d("0.01"), _d("0.01"),
                         _d("8.0"),
                         ("Central Business District", "Wuse", "Maitama")),
                        ("ABJ-02", "Gwarinpa Axis", _d("0.04"), _d("0.02"),
                         _d("9.0"), ("Gwarinpa", "Jabi", "Life Camp")),
                    )
                ),
            ),
            CityDefinition(
                name="Ibadan",
                state_region="Oyo State",
                timezone="Africa/Lagos",
                latitude=_d("7.377500"),
                longitude=_d("3.947000"),
                launch_offset_days=480,
                zones=_zones(
                    (
                        ("IBA-01", "Ibadan North", _d("0.01"), _d("0.01"),
                         _d("8.0"), ("Bodija", "Agodi", "Sango")),
                        ("IBA-02", "Ibadan Central", _d("-0.02"), _d("-0.01"),
                         _d("8.0"), ("Dugbe", "Mokola", "Ring Road")),
                    )
                ),
            ),
        ),
    ),
    MarketDefinition(
        country_code="GH",
        country_name="Ghana",
        currency="GHS",
        tax_name="Value Added Tax",
        tax_rate=_d("0.15"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("2.00"),
        delivery_base_fee=_d("8.00"),
        delivery_per_km_fee=_d("1.50"),
        delivery_minimum_fee=_d("8.00"),
        delivery_maximum_fee=_d("60.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Accra",
                state_region="Greater Accra",
                timezone="Africa/Accra",
                latitude=_d("5.603700"),
                longitude=_d("-0.187000"),
                launch_offset_days=600,
                zones=_zones(
                    (
                        ("ACC-01", "Accra Central", _d("0.01"), _d("0.01"),
                         _d("7.0"), ("Osu", "Labone", "Cantonments")),
                        ("ACC-02", "East Accra", _d("-0.02"), _d("0.04"),
                         _d("8.0"), ("East Legon", "Madina", "Adenta")),
                    )
                ),
            ),
            CityDefinition(
                name="Kumasi",
                state_region="Ashanti Region",
                timezone="Africa/Accra",
                latitude=_d("6.688500"),
                longitude=_d("-1.624400"),
                launch_offset_days=780,
                zones=_zones(
                    (
                        ("KSI-01", "Kumasi Central", _d("0.01"), _d("0.01"),
                         _d("8.0"), ("Adum", "Asokwa", "Nhyiaeso")),
                    )
                ),
            ),
        ),
    ),
    MarketDefinition(
        country_code="KE",
        country_name="Kenya",
        currency="KES",
        tax_name="Value Added Tax",
        tax_rate=_d("0.16"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("50.00"),
        delivery_base_fee=_d("150.00"),
        delivery_per_km_fee=_d("25.00"),
        delivery_minimum_fee=_d("150.00"),
        delivery_maximum_fee=_d("1500.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Nairobi",
                state_region="Nairobi County",
                timezone="Africa/Nairobi",
                latitude=_d("-1.286400"),
                longitude=_d("36.817200"),
                launch_offset_days=900,
                zones=_zones(
                    (
                        ("NBO-01", "Nairobi Central", _d("0.01"), _d("0.01"),
                         _d("7.0"), ("Westlands", "Parklands", "Kilimani")),
                        ("NBO-02", "Nairobi East", _d("-0.02"), _d("0.04"),
                         _d("8.0"), ("Kasarani", "Embakasi", "South B")),
                    )
                ),
            ),
        ),
    ),
    MarketDefinition(
        country_code="ZA",
        country_name="South Africa",
        currency="ZAR",
        tax_name="Value Added Tax",
        tax_rate=_d("0.15"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("5.00"),
        delivery_base_fee=_d("25.00"),
        delivery_per_km_fee=_d("5.00"),
        delivery_minimum_fee=_d("25.00"),
        delivery_maximum_fee=_d("250.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Johannesburg",
                state_region="Gauteng",
                timezone="Africa/Johannesburg",
                latitude=_d("-26.204100"),
                longitude=_d("28.047300"),
                launch_offset_days=1080,
                zones=_zones(
                    (
                        ("JHB-01", "Johannesburg North", _d("0.02"), _d("0.01"),
                         _d("9.0"), ("Sandton", "Rosebank", "Randburg")),
                        ("JHB-02", "Johannesburg Central", _d("-0.02"),
                         _d("-0.01"), _d("8.0"),
                         ("Braamfontein", "Melville", "Newtown")),
                    )
                ),
            ),
            CityDefinition(
                name="Cape Town",
                state_region="Western Cape",
                timezone="Africa/Johannesburg",
                latitude=_d("-33.924900"),
                longitude=_d("18.424100"),
                launch_offset_days=1260,
                zones=_zones(
                    (
                        ("CPT-01", "Cape Town Central", _d("0.01"), _d("0.01"),
                         _d("8.0"), ("City Bowl", "Sea Point", "Gardens")),
                    )
                ),
            ),
        ),
    ),
    MarketDefinition(
        country_code="RW",
        country_name="Rwanda",
        currency="RWF",
        tax_name="Value Added Tax",
        tax_rate=_d("0.18"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("500.00"),
        delivery_base_fee=_d("1000.00"),
        delivery_per_km_fee=_d("200.00"),
        delivery_minimum_fee=_d("1000.00"),
        delivery_maximum_fee=_d("10000.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Kigali",
                state_region="Kigali",
                timezone="Africa/Kigali",
                latitude=_d("-1.944100"),
                longitude=_d("30.061900"),
                launch_offset_days=1440,
                zones=_zones(
                    (
                        ("KGL-01", "Kigali Central", _d("0.01"), _d("0.01"),
                         _d("7.0"), ("Nyarutarama", "Kimihurura", "Kiyovu")),
                        ("KGL-02", "Kigali East", _d("-0.02"), _d("0.03"),
                         _d("8.0"), ("Remera", "Kimironko", "Kicukiro")),
                    )
                ),
            ),
        ),
    ),
    MarketDefinition(
        country_code="UG",
        country_name="Uganda",
        currency="UGX",
        tax_name="Value Added Tax",
        tax_rate=_d("0.18"),
        service_charge_rate=_d("0.025"),
        service_charge_flat_amount=_d("1000.00"),
        delivery_base_fee=_d("5000.00"),
        delivery_per_km_fee=_d("1000.00"),
        delivery_minimum_fee=_d("5000.00"),
        delivery_maximum_fee=_d("50000.00"),
        commission_rates=DEFAULT_COMMISSION_RATES,
        cities=(
            CityDefinition(
                name="Kampala",
                state_region="Central Region",
                timezone="Africa/Kampala",
                latitude=_d("0.347600"),
                longitude=_d("32.582500"),
                launch_offset_days=1620,
                zones=_zones(
                    (
                        ("KLA-01", "Kampala Central", _d("0.01"), _d("0.01"),
                         _d("8.0"), ("Kololo", "Nakasero", "Ntinda")),
                        ("KLA-02", "Kampala East", _d("-0.02"), _d("0.03"),
                         _d("8.0"), ("Bugolobi", "Nakawa", "Muyenga")),
                    )
                ),
            ),
        ),
    ),
)

# Every reference allocation uses this batch id, so a resumed run gets the same IDs.
REFERENCE_BATCH_ID = "reference"


def selected_markets(config: GenerationConfig) -> tuple[MarketDefinition, ...]:
    """The markets in play for this run: config.countries, in config order,
    each trimmed to its first ``max_cities_per_country`` cities (launch order)."""

    by_code = {market.country_code: market for market in MARKETS}
    missing = [code for code in config.countries if code not in by_code]
    if missing:
        raise ValueError(f"No market definition for countries {missing}.")

    limit = config.max_cities_per_country
    markets = []
    for code in config.countries:
        market = by_code[code]
        cities = tuple(sorted(market.cities, key=lambda c: c.launch_offset_days))
        if limit is not None:
            cities = cities[:limit]
        markets.append(replace(market, cities=cities))
    return tuple(markets)


# =============================================================================
# HELPERS
# =============================================================================

def _money(value: Decimal) -> Decimal:
    """Round a monetary amount to two decimal places."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _coordinate(value: Decimal) -> Decimal:
    """Round a coordinate to six decimal places."""
    return value.quantize(COORDINATE_PRECISION, rounding=ROUND_HALF_UP)


def _timestamp(value: datetime) -> datetime:
    """Normalize a timestamp to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Generation timestamps must be timezone-aware.")

    return value.astimezone(UTC)


def _validate_market_timezones() -> None:
    """Fail early if a configured IANA timezone is unavailable."""

    for market in MARKETS:
        for city in market.cities:
            try:
                ZoneInfo(city.timezone)
            except ZoneInfoNotFoundError as exc:
                raise ValueError(
                    f"Unknown timezone '{city.timezone}' "
                    f"for {city.name}, {market.country_name}."
                ) from exc


def _launch_date(
    config: GenerationConfig,
    offset_days: int,
    max_offset_days: int,
) -> date:
    """Calculate a staggered launch date inside the simulation window.

    When the window is shorter than the full launch schedule, offsets are
    compressed proportionally so cities still launch on different days
    instead of all piling up on the final day.
    """

    start = config.simulation_start.date()
    end = config.simulation_end.date()
    span_days = (end - start).days

    if span_days <= 0:
        raise ValueError("simulation_end must be later than simulation_start")

    if max_offset_days and span_days <= max_offset_days + LAUNCH_SCHEDULE_BUFFER_DAYS:
        offset_days = round(
            offset_days * span_days * LAUNCH_WINDOW_SHARE / max_offset_days
        )

    return min(start + timedelta(days=offset_days), end)


# =============================================================================
# COUNTRY GENERATION
# =============================================================================

def generate_countries(config: GenerationConfig) -> list[Country]:
    """Generate country reference records."""

    now = _timestamp(config.simulation_start)

    return [
        Country(
            country_code=market.country_code,
            country_name=market.country_name,
            default_currency=market.currency,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        for market in selected_markets(config)
    ]


# =============================================================================
# GEOGRAPHY GENERATION
# =============================================================================

def generate_geography(
    config: GenerationConfig,
    state: GenerationState,
) -> tuple[
    list[City],
    list[DeliveryZone],
    list[Neighborhood],
    list[MarketLaunch],
]:
    """Generate cities, delivery zones, neighborhoods and market launches."""

    cities: list[City] = []
    zones: list[DeliveryZone] = []
    neighborhoods: list[Neighborhood] = []
    launches: list[MarketLaunch] = []

    now = _timestamp(config.simulation_start)

    city_definitions = [
        (market, city)
        for market in selected_markets(config)
        for city in market.cities
    ]
    max_offset_days = max(city.launch_offset_days for _, city in city_definitions)

    # IDs come from GenerationState; we never assume they start at 1.
    # The generated records are the source of truth for all links.
    city_ids = iter(
        state.allocate_ids("cities", len(city_definitions), REFERENCE_BATCH_ID)
    )

    zone_ids = iter(
        state.allocate_ids(
            "delivery_zones",
            sum(len(city.zones) for _, city in city_definitions),
            REFERENCE_BATCH_ID,
        )
    )

    neighborhood_ids = iter(
        state.allocate_ids(
            "neighborhoods",
            sum(
                len(zone.neighborhoods)
                for _, city in city_definitions
                for zone in city.zones
            ),
            REFERENCE_BATCH_ID,
        )
    )

    launch_ids = iter(
        state.allocate_ids("market_launches", len(city_definitions), REFERENCE_BATCH_ID)
    )

    for market, city_definition in city_definitions:
        city_id = next(city_ids)

        cities.append(
            City(
                city_id=city_id,
                country_code=market.country_code,
                city_name=city_definition.name,
                state_region=city_definition.state_region,
                timezone=city_definition.timezone,
                latitude=city_definition.latitude,
                longitude=city_definition.longitude,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
        )

        launches.append(
            MarketLaunch(
                market_launch_id=next(launch_ids),
                city_id=city_id,
                launch_date=_launch_date(
                    config,
                    city_definition.launch_offset_days,
                    max_offset_days,
                ),
                launch_status="active",
                launch_notes=(
                    "Synthetic market launch for portfolio simulation."
                ),
                created_at=now,
                updated_at=now,
            )
        )

        for zone_definition in city_definition.zones:
            zone_id = next(zone_ids)

            zone_latitude = _coordinate(
                city_definition.latitude + zone_definition.latitude_offset
            )
            zone_longitude = _coordinate(
                city_definition.longitude + zone_definition.longitude_offset
            )

            zones.append(
                DeliveryZone(
                    delivery_zone_id=zone_id,
                    city_id=city_id,
                    zone_code=zone_definition.code,
                    zone_name=zone_definition.name,
                    latitude=zone_latitude,
                    longitude=zone_longitude,
                    coverage_radius_km=zone_definition.coverage_radius_km,
                    is_active=True,
                    created_at=now,
                    updated_at=now,
                )
            )

            for definition in zone_definition.neighborhoods:
                neighborhoods.append(
                    Neighborhood(
                        neighborhood_id=next(neighborhood_ids),
                        city_id=city_id,
                        neighborhood_name=definition.name,
                        latitude=_coordinate(
                            zone_latitude + definition.latitude_offset
                        ),
                        longitude=_coordinate(
                            zone_longitude + definition.longitude_offset
                        ),
                        delivery_zone_id=zone_id,
                        is_active=True,
                        created_at=now,
                        updated_at=now,
                    )
                )

    return cities, zones, neighborhoods, launches


# =============================================================================
# MARKET CONFIGURATION GENERATION
# =============================================================================

def generate_tax_configs(
    config: GenerationConfig,
    state: GenerationState,
) -> list[TaxConfig]:
    """Generate one initial VAT configuration per country."""

    now = _timestamp(config.simulation_start)
    markets = selected_markets(config)
    ids = state.allocate_ids("tax_configs", len(markets), REFERENCE_BATCH_ID)

    return [
        TaxConfig(
            tax_config_id=tax_id,
            country_code=market.country_code,
            tax_name=market.tax_name,
            tax_type="vat",
            tax_rate=market.tax_rate,
            currency=market.currency,
            effective_from=now,
            effective_to=EFFECTIVE_END,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        for tax_id, market in zip(ids, markets, strict=True)
    ]


def generate_delivery_fee_configs(
    config: GenerationConfig,
    state: GenerationState,
    cities: Sequence[City],
    zones: Sequence[DeliveryZone],
) -> list[DeliveryFeeConfig]:
    """Generate an initial delivery fee configuration for every zone.

    DeliveryZone.city_id -> City.country_code -> MarketDefinition.
    No assumption is made about numeric city IDs.
    """

    city_by_id = {city.city_id: city for city in cities}
    market_by_country = {m.country_code: m for m in MARKETS}

    now = _timestamp(config.simulation_start)
    ids = state.allocate_ids("delivery_fee_configs", len(zones), REFERENCE_BATCH_ID)

    records: list[DeliveryFeeConfig] = []

    for config_id, zone in zip(ids, zones, strict=True):
        city = city_by_id.get(zone.city_id)
        if city is None:
            raise ValueError(
                f"Delivery zone {zone.delivery_zone_id} references "
                f"unknown city_id={zone.city_id}."
            )

        market = market_by_country.get(city.country_code)
        if market is None:
            raise ValueError(
                f"City {city.city_id} references unknown "
                f"country_code={city.country_code}."
            )

        records.append(
            DeliveryFeeConfig(
                delivery_fee_config_id=config_id,
                delivery_zone_id=zone.delivery_zone_id,
                currency=market.currency,
                min_distance_km=Decimal("0.00"),
                # Fees apply up to the edge of the zone's coverage area.
                max_distance_km=zone.coverage_radius_km,
                base_fee=_money(market.delivery_base_fee),
                per_km_fee=_money(market.delivery_per_km_fee),
                minimum_fee=_money(market.delivery_minimum_fee),
                maximum_fee=_money(market.delivery_maximum_fee),
                effective_from=now,
                effective_to=EFFECTIVE_END,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
        )

    return records


def generate_restaurant_commission_configs(
    config: GenerationConfig,
    state: GenerationState,
) -> list[RestaurantCommissionConfig]:
    """Generate commission configurations for each country and tier."""

    definitions = [
        (market, tier, rate)
        for market in selected_markets(config)
        for tier, rate in market.commission_rates
    ]

    ids = state.allocate_ids(
        "restaurant_commission_configs",
        len(definitions),
        REFERENCE_BATCH_ID,
    )
    now = _timestamp(config.simulation_start)

    return [
        RestaurantCommissionConfig(
            restaurant_commission_config_id=config_id,
            country_code=market.country_code,
            restaurant_tier=tier,
            commission_rate=rate,
            currency=market.currency,
            effective_from=now,
            effective_to=EFFECTIVE_END,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        for config_id, (market, tier, rate) in zip(
            ids, definitions, strict=True
        )
    ]


def generate_service_charge_configs(
    config: GenerationConfig,
    state: GenerationState,
) -> list[ServiceChargeConfig]:
    """Generate percentage and flat service charge configurations."""

    definitions: list[
        tuple[
            MarketDefinition,
            str,
            str,
            Decimal | None,
            Decimal | None,
        ]
    ] = []

    for market in selected_markets(config):
        definitions.append(
            (
                market,
                "Standard percentage service charge",
                "percentage",
                market.service_charge_rate,
                None,
            )
        )
        definitions.append(
            (
                market,
                "Standard flat service charge",
                "flat",
                None,
                market.service_charge_flat_amount,
            )
        )

    ids = state.allocate_ids("service_charge_configs", len(definitions), REFERENCE_BATCH_ID)
    now = _timestamp(config.simulation_start)

    return [
        ServiceChargeConfig(
            service_charge_config_id=config_id,
            name=name,
            charge_type=charge_type,
            percentage_rate=percentage_rate,
            flat_amount=(
                _money(flat_amount) if flat_amount is not None else None
            ),
            min_amount=None,
            max_amount=None,
            currency=market.currency,
            country_code=market.country_code,
            effective_from=now,
            effective_to=EFFECTIVE_END,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        for config_id, (
            market,
            name,
            charge_type,
            percentage_rate,
            flat_amount,
        ) in zip(ids, definitions, strict=True)
    ]


# =============================================================================
# VALIDATION
# =============================================================================

def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(f"Reference data integrity error: {message}")


def validate_reference_data(data: ReferenceData) -> None:
    """Verify every foreign-key relationship in the generated dataset."""

    country_currency = {
        c.country_code: c.default_currency for c in data.countries
    }
    _require(
        len(country_currency) == len(data.countries),
        "duplicate country_code.",
    )

    city_by_id = {c.city_id: c for c in data.cities}
    _require(len(city_by_id) == len(data.cities), "duplicate city_id.")

    for city in data.cities:
        _require(
            city.country_code in country_currency,
            f"city {city.city_id} has unknown country {city.country_code}.",
        )

    zone_by_id = {z.delivery_zone_id: z for z in data.delivery_zones}
    _require(
        len(zone_by_id) == len(data.delivery_zones),
        "duplicate delivery_zone_id.",
    )
    for zone in data.delivery_zones:
        _require(
            zone.city_id in city_by_id,
            f"zone {zone.delivery_zone_id} has unknown city {zone.city_id}.",
        )

    neighborhood_ids = set()
    for hood in data.neighborhoods:
        _require(
            hood.neighborhood_id not in neighborhood_ids,
            f"duplicate neighborhood_id {hood.neighborhood_id}.",
        )
        neighborhood_ids.add(hood.neighborhood_id)

        zone = zone_by_id.get(hood.delivery_zone_id)
        _require(
            zone is not None,
            f"neighborhood {hood.neighborhood_id} has unknown zone.",
        )
        _require(
            zone.city_id == hood.city_id,
            f"neighborhood {hood.neighborhood_id} city_id does not "
            "match its delivery zone's city_id.",
        )

    launch_cities = [launch.city_id for launch in data.market_launches]
    _require(
        sorted(launch_cities) == sorted(city_by_id),
        "every city must have exactly one market launch.",
    )

    for tax in data.tax_configs:
        _require(
            country_currency.get(tax.country_code) == tax.currency,
            f"tax config {tax.tax_config_id} country/currency mismatch.",
        )

    for commission in data.restaurant_commission_configs:
        _require(
            country_currency.get(commission.country_code)
            == commission.currency,
            "commission config country/currency mismatch.",
        )

    for charge in data.service_charge_configs:
        _require(
            country_currency.get(charge.country_code) == charge.currency,
            "service charge config country/currency mismatch.",
        )

    fee_zone_ids = [f.delivery_zone_id for f in data.delivery_fee_configs]
    _require(
        sorted(fee_zone_ids) == sorted(zone_by_id),
        "every delivery zone must have exactly one delivery fee config.",
    )
    for fee in data.delivery_fee_configs:
        zone = zone_by_id[fee.delivery_zone_id]
        country_code = city_by_id[zone.city_id].country_code
        _require(
            country_currency[country_code] == fee.currency,
            f"delivery fee {fee.delivery_fee_config_id} currency mismatch.",
        )


# =============================================================================
# MAIN GENERATION ENTRY POINT
# =============================================================================

def generate_reference_data(
    config: GenerationConfig,
    state: GenerationState,
) -> ReferenceData:
    """Generate all reference and market configuration records in memory.

    Only the markets in ``config.countries`` are generated. Persistence is
    handled separately: call ``mark_reference_data_complete`` after the
    records are stored.
    """

    _validate_market_timezones()

    # Safe to call again on a resumed run: every allocation uses
    # REFERENCE_BATCH_ID, so the same IDs (and therefore identical records)
    # come back. The caller decides whether they still need to be written.

    countries = generate_countries(config)

    cities, delivery_zones, neighborhoods, market_launches = (
        generate_geography(config, state)
    )

    data = ReferenceData(
        countries=countries,
        cities=cities,
        delivery_zones=delivery_zones,
        neighborhoods=neighborhoods,
        market_launches=market_launches,
        tax_configs=generate_tax_configs(config, state),
        delivery_fee_configs=generate_delivery_fee_configs(
            config, state, cities, delivery_zones
        ),
        restaurant_commission_configs=(
            generate_restaurant_commission_configs(config, state)
        ),
        service_charge_configs=generate_service_charge_configs(
            config, state
        ),
    )

    validate_reference_data(data)

    return data


def mark_reference_data_complete(state: GenerationState) -> None:
    """Mark reference data as persisted. Call only after a successful write."""

    state.mark_step_completed(REFERENCE_DATA_STEP)
    state.save()