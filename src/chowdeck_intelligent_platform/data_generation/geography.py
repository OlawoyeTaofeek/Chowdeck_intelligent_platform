"""Coordinates, distances and street addresses for the simulated cities."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import ROUND_HALF_UP, Decimal

from .models import City, Country, Neighborhood
from .reference_data import ReferenceData

COORDINATE_PRECISION = Decimal("0.000001")
KM_PRECISION = Decimal("0.01")

# Straight-line distance understates a real route; ~1.3 is typical for African cities.
ROAD_FACTOR = 1.3
MIN_DELIVERY_KM = Decimal("0.30")

# 1 degree of latitude is ~111 km.
KM_PER_DEGREE = 111.0

STREET_NAMES: dict[str, tuple[str, ...]] = {
    "NG": (
        "Adeola Odeku",
        "Awolowo",
        "Admiralty",
        "Allen",
        "Opebi",
        "Bode Thomas",
        "Adetokunbo Ademola",
        "Aminu Kano",
        "Herbert Macaulay",
        "Ogunlana",
        "Toyin",
        "Isaac John",
        "Ahmadu Bello",
        "Ademola Adetokunbo",
        "Ago Palace",
    ),
    "GH": (
        "Oxford",
        "Liberation",
        "Independence",
        "Ring Road",
        "Cantonments",
        "Spintex",
        "Labone",
        "Nsawam",
        "Kwame Nkrumah",
        "Airport",
        "Osu Badu",
    ),
    "KE": (
        "Ngong",
        "Argwings Kodhek",
        "Waiyaki",
        "Thika",
        "Lenana",
        "Mombasa",
        "Ngara",
        "Gitanga",
        "Muthaiga",
        "Kiambu",
    ),
    "ZA": (
        "Jan Smuts",
        "Oxford",
        "Main",
        "Bree",
        "Long",
        "Kloof",
        "Rivonia",
        "Grayston",
        "Church",
        "Beach",
    ),
    "RW": ("KG 7", "KN 3", "KG 11", "KN 5", "KG 9", "KK 15", "KG 17", "KN 2"),
    "UG": (
        "Kampala",
        "Jinja",
        "Entebbe",
        "Bukoto",
        "Acacia",
        "Kira",
        "Ntinda",
        "Bombo",
        "Luthuli",
        "Lugogo",
    ),
}
STREET_SUFFIXES = ("Street", "Road", "Close", "Avenue", "Crescent", "Way")
LANDMARKS = (
    "the petrol station",
    "the primary school",
    "the main market",
    "the bank",
    "the church",
    "the mosque",
    "the supermarket",
    "the police station",
    "the pharmacy",
    "the roundabout",
    "the estate gate",
    "the bus stop",
)


def coordinate(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(COORDINATE_PRECISION, rounding=ROUND_HALF_UP)


def scatter(
    rng: random.Random,
    latitude: Decimal | None,
    longitude: Decimal | None,
    max_km: float,
) -> tuple[Decimal | None, Decimal | None]:
    """A point up to ``max_km`` from (latitude, longitude), uniform over the disc."""
    if latitude is None or longitude is None:
        return None, None
    distance = max_km * math.sqrt(rng.random())
    bearing = rng.uniform(0, 2 * math.pi)
    d_lat = distance * math.cos(bearing) / KM_PER_DEGREE
    cos_lat = max(0.2, math.cos(math.radians(float(latitude))))
    d_lon = distance * math.sin(bearing) / (KM_PER_DEGREE * cos_lat)
    return coordinate(float(latitude) + d_lat), coordinate(float(longitude) + d_lon)


def haversine_km(
    lat1: Decimal | float, lon1: Decimal | float, lat2: Decimal | float, lon2: Decimal | float
) -> float:
    lat1, lon1, lat2, lon2 = (math.radians(float(v)) for v in (lat1, lon1, lat2, lon2))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def route_km(
    lat1: Decimal | None, lon1: Decimal | None, lat2: Decimal | None, lon2: Decimal | None
) -> Decimal | None:
    """Estimated road distance, at least MIN_DELIVERY_KM."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    km = Decimal(str(haversine_km(lat1, lon1, lat2, lon2) * ROAD_FACTOR))
    return max(km, MIN_DELIVERY_KM).quantize(KM_PRECISION, rounding=ROUND_HALF_UP)


def street_address(rng: random.Random, country_code: str, area: str | None = None) -> str:
    streets = STREET_NAMES.get(country_code, STREET_NAMES["NG"])
    number = rng.randint(1, 160)
    street = rng.choice(streets)
    if country_code == "RW":  # Kigali uses coded streets: "KG 7 Ave"
        line = f"{number} {street} Ave"
    else:
        line = f"{number} {street} {rng.choice(STREET_SUFFIXES)}"
    return f"{line}, {area}" if area else line


def landmark(rng: random.Random) -> str:
    return f"{rng.choice(('Near', 'Opposite', 'Beside', 'Behind'))} {rng.choice(LANDMARKS)}"


# =============================================================================
# The simulated world: reference data indexed for the entity generators
# =============================================================================

# Share of platform demand per market, and per city in launch order.
COUNTRY_SHARES = {"NG": 0.55, "GH": 0.14, "KE": 0.10, "ZA": 0.09, "RW": 0.06, "UG": 0.06}
CITY_RANK_SHARES = (1.0, 0.45, 0.30, 0.20)


@dataclass(frozen=True, slots=True)
class CityInfo:
    city: City
    country: Country
    launch_at: datetime
    weight: float
    neighborhoods: tuple[Neighborhood, ...]


class World:
    """Read-only lookups over ReferenceData shared by every generator."""

    def __init__(self, reference: ReferenceData) -> None:
        self.reference = reference
        countries = {c.country_code: c for c in reference.countries}
        launches = {m.city_id: m for m in reference.market_launches}
        hoods: dict[int, list[Neighborhood]] = {}
        for n in reference.neighborhoods:
            hoods.setdefault(n.city_id, []).append(n)

        rank: dict[str, int] = {}
        cities: list[CityInfo] = []
        for city in sorted(reference.cities, key=lambda c: launches[c.city_id].launch_date):
            position = rank.get(city.country_code, 0)
            rank[city.country_code] = position + 1
            launch = launches[city.city_id]
            cities.append(
                CityInfo(
                    city=city,
                    country=countries[city.country_code],
                    launch_at=datetime.combine(launch.launch_date, time.min, tzinfo=UTC),
                    weight=COUNTRY_SHARES.get(city.country_code, 0.05)
                    * CITY_RANK_SHARES[min(position, len(CITY_RANK_SHARES) - 1)],
                    neighborhoods=tuple(hoods.get(city.city_id, ())),
                )
            )
        self.cities: tuple[CityInfo, ...] = tuple(cities)
        self.city_by_id = {info.city.city_id: info for info in cities}
        self.neighborhood_by_id = {n.neighborhood_id: n for n in reference.neighborhoods}
        self.zone_by_id = {z.delivery_zone_id: z for z in reference.delivery_zones}
        self.fee_config_by_zone = {
            f.delivery_zone_id: f for f in reference.delivery_fee_configs if f.is_active
        }
        self.tax_by_country = {t.country_code: t for t in reference.tax_configs if t.is_active}
        self.service_charge_by_country = {
            s.country_code: s
            for s in reference.service_charge_configs
            if s.is_active and s.charge_type == "percentage"
        }
        self.commission_by_country_tier = {
            (c.country_code, c.restaurant_tier): c
            for c in reference.restaurant_commission_configs
            if c.is_active
        }

    def launched_cities(self, at: datetime) -> list[CityInfo]:
        return [info for info in self.cities if info.launch_at <= at]

    def pick_city(self, rng: random.Random, at: datetime) -> CityInfo:
        """A city that has launched by ``at``, weighted by market size."""
        options = self.launched_cities(at) or [self.cities[0]]
        return rng.choices(options, weights=[o.weight for o in options], k=1)[0]
