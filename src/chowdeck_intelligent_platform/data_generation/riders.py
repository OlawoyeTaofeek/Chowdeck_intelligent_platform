"""Generate delivery riders.

Riders are supply, like restaurants: a launch crew per city, then steady
growth. Their count is derived from the restaurant count (there is no separate
volume target). Rules: (city_id, country_code) -> cities, the delivery zone is
in the rider's city, phone_number / email are unique, and vehicle_type,
rider_status and availability_status use the allowed CHECK values.
"""

from __future__ import annotations

import random
import string
from datetime import timedelta

from .catalog import FEMALE_FIRST_NAMES, LAST_NAMES, MALE_FIRST_NAMES, email_slug, phone_number
from .config import GenerationConfig
from .distributions import make_rng, weighted_choice
from .geography import World
from .models import Rider
from .restaurants import supply_schedule
from .state import GenerationState

ENTITY = "riders"
POPULATION_BATCH_ID = "population"
MIN_LAUNCH_RIDERS = 4
RIDERS_PER_RESTAURANT = 1.5

VEHICLE_WEIGHTS = (
    ("motorcycle", 0.76),
    ("bicycle", 0.09),
    ("car", 0.09),
    ("van", 0.02),
    ("on_foot", 0.04),
)
STATUS_WEIGHTS = (("active", 0.84), ("onboarding", 0.05), ("inactive", 0.08), ("suspended", 0.03))
# Riders who can be given deliveries (inactive / suspended ones worked before they stopped).
ASSIGNABLE_STATUSES = frozenset({"active", "inactive", "suspended"})


def rider_count(config: GenerationConfig, world: World) -> int:
    return max(
        MIN_LAUNCH_RIDERS * len(world.cities),
        round(config.volumes.restaurants * RIDERS_PER_RESTAURANT),
    )


def _plate(rng: random.Random, country: str) -> str:
    letters = string.ascii_uppercase
    if country == "NG":
        return f"{''.join(rng.choices(letters, k=3))}-{rng.randint(100, 999)}{''.join(rng.choices(letters, k=2))}"
    if country == "GH":
        return f"GR-{rng.randint(1000, 9999)}-{rng.randint(10, 26)}"
    if country == "KE":
        return (
            f"KM{''.join(rng.choices(letters, k=2))} {rng.randint(100, 999)}{rng.choice(letters)}"
        )
    return f"{''.join(rng.choices(letters, k=2))} {rng.randint(10, 99)} {''.join(rng.choices(letters, k=2))}"


def generate_riders(config: GenerationConfig, world: World, state: GenerationState) -> list[Rider]:
    """All riders, ordered by rider_id (= join order)."""
    rng = make_rng(config.seed, ENTITY)
    schedule = supply_schedule(rng, config, world, rider_count(config, world), MIN_LAUNCH_RIDERS)
    if not schedule:
        return []

    ids = state.allocate_ids(ENTITY, len(schedule), POPULATION_BATCH_ID)
    phones: set[str] = set()
    riders: list[Rider] = []
    launch_crew = {info.city.city_id: 0 for info in world.cities}

    for rider_id, (joined_at, city) in zip(ids, schedule, strict=True):
        country = city.city.country_code
        is_female = rng.random() < 0.08
        first = rng.choice((FEMALE_FIRST_NAMES if is_female else MALE_FIRST_NAMES)[country])
        last = rng.choice(LAST_NAMES[country])
        phone = phone_number(rng, country)
        while phone in phones:
            phone = phone_number(rng, country)
        phones.add(phone)

        vehicle = weighted_choice(rng, VEHICLE_WEIGHTS)
        status = weighted_choice(rng, STATUS_WEIGHTS)
        # Every city keeps a crew of active riders from launch day.
        if launch_crew[city.city.city_id] < MIN_LAUNCH_RIDERS:
            launch_crew[city.city.city_id] += 1
            status = "active"
        neighborhood = rng.choice(city.neighborhoods)

        riders.append(
            Rider(
                rider_id=rider_id,
                first_name=first,
                last_name=last,
                phone_number=phone,
                email=(
                    f"{email_slug(first)}.{email_slug(last)}.r{rider_id}@example.com"
                    if rng.random() < 0.7
                    else None
                ),
                date_of_birth=(joined_at - timedelta(days=rng.randint(19 * 365, 48 * 365))).date(),
                vehicle_type=vehicle,
                vehicle_number=_plate(rng, country)
                if vehicle in {"motorcycle", "car", "van"}
                else None,
                city=city.city.city_name,
                state=city.city.state_region or city.city.city_name,
                country_code=country,
                city_id=city.city.city_id,
                delivery_zone_id=neighborhood.delivery_zone_id,
                rider_status=status,
                availability_status=(
                    weighted_choice(rng, (("available", 0.45), ("offline", 0.55)))
                    if status == "active"
                    else "offline"
                ),
                # Rating and last_active_at are refreshed from deliveries and reviews.
                rating=None,
                joined_at=joined_at,
                last_active_at=None,
                created_at=joined_at,
                updated_at=joined_at,
            )
        )
    return riders
