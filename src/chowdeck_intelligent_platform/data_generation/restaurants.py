"""Generate restaurants (vendors).

Supply arrives in two waves per city:
    * launch partners: ``initial_supply_fraction`` of all restaurants (at least
      MIN_LAUNCH_RESTAURANTS per city) are onboarded in the hours after the
      city launches, so the first customers have somewhere to order from;
    * the rest join over time, following the same growth curve as demand.

Rules: (city_id, country_code) -> cities; neighborhood and delivery zone are in
the restaurant's city; commission_rate equals the market's configured rate for
the restaurant's tier (orders snapshot that same config); cuisine_type and
restaurant_status use the values allowed by the CHECK constraints.
"""

from __future__ import annotations

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from .catalog import (
    BRAND_SHARE,
    FEMALE_FIRST_NAMES,
    LAST_NAMES,
    MALE_FIRST_NAMES,
    NAME_PARTS,
    PRICE_SCALES,
    RESTAURANT_BRANDS,
    RESTAURANT_NAME_PATTERNS,
    cuisine_weights,
    email_slug,
    phone_number,
)
from .config import GenerationConfig
from .distributions import (
    make_rng,
    round_to_step,
    sample_time_between,
    split_total,
    weighted_choice,
)
from .geography import CityInfo, World, scatter, street_address
from .models import Restaurant
from .state import GenerationState

ENTITY = "restaurants"
POPULATION_BATCH_ID = "population"
MIN_LAUNCH_RESTAURANTS = 3

TIER_WEIGHTS = (("standard", 0.70), ("premium", 0.20), ("enterprise", 0.10))
STATUS_WEIGHTS = (("active", 0.92), ("inactive", 0.06), ("suspended", 0.02))
BUSINESS_SUFFIXES = ("Ltd", "Limited", "Enterprises", "Foods Ltd", "Hospitality Ltd")
REGISTRATION_PREFIX = {"NG": "RC", "GH": "CS", "KE": "PVT-", "ZA": "K", "RW": "", "UG": "UG"}

# Minimum basket, in NGN, by tier (converted per market).
MIN_ORDER_NGN = {
    "standard": (0, 1500, 2000),
    "premium": (2500, 3000, 5000),
    "enterprise": (0, 1000),
}


def supply_schedule(
    rng: random.Random,
    config: GenerationConfig,
    world: World,
    count: int,
    min_per_city: int,
) -> list[tuple[datetime, CityInfo]]:
    """When and where ``count`` supply units (restaurants, riders) appear."""
    if count == 0:
        return []
    cities = list(world.cities)
    total_weight = sum(c.weight for c in cities)
    launch_counts = [
        max(min_per_city, round(count * config.initial_supply_fraction * c.weight / total_weight))
        for c in cities
    ]
    if sum(launch_counts) > count:  # tiny runs: share what there is
        launch_counts = split_total(count, [c.weight for c in cities])

    schedule: list[tuple[datetime, CityInfo]] = []
    for city, n in zip(cities, launch_counts, strict=True):
        for _ in range(n):
            schedule.append((city.launch_at + timedelta(minutes=rng.randint(0, 360)), city))

    for _ in range(count - len(schedule)):
        at = sample_time_between(
            rng, config.simulation_start, config.simulation_end, growth=config.growth
        )
        city = world.pick_city(rng, at)
        schedule.append((max(at, city.launch_at), city))

    schedule.sort(key=lambda item: item[0])
    return schedule


def _name(rng: random.Random, cuisine: str, country: str) -> str:
    pattern = rng.choice(RESTAURANT_NAME_PATTERNS.get(cuisine, RESTAURANT_NAME_PATTERNS["other"]))
    person = rng.choice(MALE_FIRST_NAMES[country] + FEMALE_FIRST_NAMES[country])
    return pattern.format(n=person, p=rng.choice(NAME_PARTS))


def _brand_branch(
    rng: random.Random, country: str, neighborhood: str, taken: set[str]
) -> tuple[str, str] | None:
    """(branch name, cuisine) of a real brand not yet in this neighborhood, or None.

    None in (1 - BRAND_SHARE) of calls, when the market has no brands, or when every brand
    already has a branch here: the caller then makes one of our own fictional kitchens.
    The business_name stays a local company: branches are run by franchisees.
    """
    if rng.random() >= BRAND_SHARE:
        return None
    options = [
        ((brand, cuisine), weight)
        for brand, cuisine, weight in RESTAURANT_BRANDS.get(country, ())
        if f"{brand} {neighborhood}" not in taken
    ]
    if not options:
        return None
    brand, cuisine = weighted_choice(rng, options)
    return f"{brand} {neighborhood}", cuisine


def _registration_number(rng: random.Random, country: str) -> str | None:
    if rng.random() < 0.12:
        return None
    return f"{REGISTRATION_PREFIX.get(country, '')}{rng.randint(100_000, 9_999_999)}"


def generate_restaurants(
    config: GenerationConfig, world: World, state: GenerationState
) -> list[Restaurant]:
    """All restaurants, ordered by restaurant_id (= onboarding order)."""
    count = config.volumes.restaurants
    rng = make_rng(config.seed, ENTITY)
    schedule = supply_schedule(rng, config, world, count, MIN_LAUNCH_RESTAURANTS)
    if not schedule:
        return []

    ids = state.allocate_ids(ENTITY, len(schedule), POPULATION_BATCH_ID)
    restaurants: list[Restaurant] = []
    branches: set[str] = set()  # one branch per brand per neighborhood

    for restaurant_id, (created_at, city) in zip(ids, schedule, strict=True):
        country = city.city.country_code
        neighborhood = rng.choice(city.neighborhoods)
        branch = _brand_branch(rng, country, neighborhood.neighborhood_name, branches)
        if branch:
            name, cuisine = branch
            branches.add(name)
        else:
            cuisine = weighted_choice(rng, cuisine_weights(country))
            name = _name(rng, cuisine, country)
        tier = weighted_choice(rng, TIER_WEIGHTS)
        commission = world.commission_by_country_tier[(country, tier)]
        status = weighted_choice(rng, STATUS_WEIGHTS)
        latitude, longitude = scatter(rng, neighborhood.latitude, neighborhood.longitude, 1.2)
        scale = PRICE_SCALES[country]
        min_order = (
            round_to_step(rng.choice(MIN_ORDER_NGN[tier]) * scale.factor, scale.step)
            if rng.random() < 0.6
            else Decimal("0.00")
        )
        owner = rng.choice(LAST_NAMES[country])
        slug = email_slug(name)[:24] or "restaurant"

        restaurants.append(
            Restaurant(
                restaurant_id=restaurant_id,
                restaurant_name=name,
                description=f"{cuisine.replace('_', ' ').title()} favourites in "
                f"{neighborhood.neighborhood_name}, {city.city.city_name}.",
                business_name=f"{owner} {rng.choice(BUSINESS_SUFFIXES)}",
                business_registration_number=_registration_number(rng, country),
                logo_url=f"https://cdn.example.com/restaurants/{restaurant_id}/logo.png",
                banner_url=(
                    f"https://cdn.example.com/restaurants/{restaurant_id}/banner.jpg"
                    if rng.random() < 0.8
                    else None
                ),
                cuisine_type=cuisine,
                phone_number=phone_number(rng, country),
                email=f"{slug}{restaurant_id}@example.com" if rng.random() < 0.85 else None,
                city=city.city.city_name,
                state=city.city.state_region or city.city.city_name,
                country=city.country.country_name,
                country_code=country,
                city_id=city.city.city_id,
                neighborhood_id=neighborhood.neighborhood_id,
                delivery_zone_id=neighborhood.delivery_zone_id,
                address=street_address(rng, country, neighborhood.neighborhood_name),
                latitude=latitude,
                longitude=longitude,
                # Ratings start empty; the loader refreshes them from reviews.
                rating=None,
                rating_count=0,
                restaurant_status=status,
                restaurant_tier=tier,
                commission_rate=commission.commission_rate,
                avg_prep_time_minutes=rng.randint(10, 35),
                min_order_amount=min_order,
                accepting_orders=status == "active" and rng.random() < 0.96,
                opens_at=time(rng.choice((7, 8, 9, 10)), rng.choice((0, 30))),
                closes_at=time(rng.choice((20, 21, 22, 23)), rng.choice((0, 30))),
                is_active=status == "active",
                created_at=created_at,
                updated_at=created_at,
            )
        )
    return restaurants
