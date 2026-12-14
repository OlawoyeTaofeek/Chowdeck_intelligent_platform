"""Generate the customer population.

Rules the rows must satisfy (database CHECKs / FKs and validation.py):
    * country_code -> countries, (city_id, country_code) -> cities,
      (neighborhood_id, city_id) -> neighborhoods.
    * A customer signs up only in a city that has already launched.
    * email and phone_number are unique; status / channel / gender use the
      allowed values from config.CustomerSettings.

The whole population is generated in one deterministic pass: same seed, same
customers. IDs are assigned in signup order, so customer_id grows with
signup_at (like a real identity column), and they come from GenerationState
under a fixed batch id, so a resumed run gets exactly the same IDs.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .catalog import EMAIL_DOMAINS, email_slug, phone_number
from .config import GenerationConfig
from .distributions import SIGNUP_HOUR_WEIGHTS, make_rng, sample_time_between, weighted_choice
from .geography import CityInfo, World
from .models import Customer
from .names import person_name
from .state import GenerationState

ENTITY = "customers"
POPULATION_BATCH_ID = "population"

# Age at signup: most food-delivery users are young adults.
AGE_BUCKETS = ((18, 24, 0.24), (25, 34, 0.42), (35, 44, 0.21), (45, 54, 0.09), (55, 70, 0.04))


@dataclass(frozen=True, slots=True)
class _Draft:
    signup_at: datetime
    city: CityInfo
    neighborhood_id: int | None
    first_name: str
    last_name: str
    gender: str | None
    date_of_birth: date | None
    email: str
    phone_number: str
    email_verified: bool
    phone_verified: bool
    signup_channel: str | None
    customer_status: str


def _gender_and_name(
    rng: random.Random, config: GenerationConfig, country: str, city: str
) -> tuple[str | None, str, str]:
    """(gender, first_name, last_name); both names from one ethnic group (names.py)."""
    settings = config.customers
    is_female = rng.random() < 0.5
    first, last = person_name(rng, country, city, is_female)
    roll = rng.random()
    if roll < settings.p_gender_null:
        return None, first, last
    if roll < settings.p_gender_null + settings.p_gender_other:
        return rng.choice(("other", "prefer_not_to_say")), first, last
    return ("female" if is_female else "male"), first, last


def _date_of_birth(
    rng: random.Random, config: GenerationConfig, signup_at: datetime
) -> date | None:
    settings = config.customers
    if rng.random() < settings.p_dob_null:
        return None
    buckets = [
        (lo, hi, w)
        for lo, hi, w in AGE_BUCKETS
        if hi >= settings.min_age and lo <= settings.max_age
    ]
    lo, hi, _ = rng.choices(buckets, weights=[w for *_, w in buckets], k=1)[0]
    age = rng.randint(max(lo, settings.min_age), min(hi, settings.max_age))
    return signup_at.date() - timedelta(days=age * 365 + rng.randrange(365))


def _unique_email(
    rng: random.Random, first: str, last: str, dob: date | None, taken: set[str]
) -> str:
    f, la = email_slug(first), email_slug(last)
    domain = weighted_choice(rng, EMAIL_DOMAINS)
    year = str(dob.year) if dob else ""
    patterns = (
        f"{f}.{la}",
        f"{f}{la}",
        f"{f}_{la}{year[-2:]}",
        f"{f[0]}{la}",
        f"{la}.{f}",
        f"{f}{year}",
    )
    local = rng.choice(patterns)
    email = f"{local}@{domain}"
    while email in taken:
        email = f"{local}{rng.randint(1, 9999)}@{domain}"
    taken.add(email)
    return email


def _unique_phone(rng: random.Random, country: str, taken: set[str]) -> str:
    number = phone_number(rng, country)
    while number in taken:
        number = phone_number(rng, country)
    taken.add(number)
    return number


def generate_customers(
    config: GenerationConfig, world: World, state: GenerationState
) -> list[Customer]:
    """The full customer population, ordered by customer_id (= signup order)."""
    count = config.volumes.customers
    if count == 0:
        return []

    settings = config.customers
    rng = make_rng(config.seed, ENTITY)
    emails: set[str] = set()
    phones: set[str] = set()
    drafts: list[_Draft] = []

    for _ in range(count):
        signup_at = sample_time_between(
            rng,
            config.simulation_start,
            config.simulation_end,
            growth=config.growth,
            hour_weights=SIGNUP_HOUR_WEIGHTS,
        )
        city = world.pick_city(rng, signup_at)
        signup_at = max(signup_at, city.launch_at)
        country = city.city.country_code

        gender, first, last = _gender_and_name(rng, config, country, city.city.city_name)
        dob = _date_of_birth(rng, config, signup_at)

        neighborhood_id = None
        if city.neighborhoods and rng.random() >= settings.p_neighborhood_null:
            neighborhood_id = rng.choice(city.neighborhoods).neighborhood_id

        channel = None
        if rng.random() >= settings.p_channel_null:
            channel = weighted_choice(rng, settings.channel_weights)

        drafts.append(
            _Draft(
                signup_at=signup_at,
                city=city,
                neighborhood_id=neighborhood_id,
                first_name=first,
                last_name=last,
                gender=gender,
                date_of_birth=dob,
                email=_unique_email(rng, first, last, dob, emails),
                phone_number=_unique_phone(rng, country, phones),
                email_verified=rng.random() < settings.p_email_verified,
                phone_verified=rng.random() < settings.p_phone_verified,
                signup_channel=channel,
                customer_status=weighted_choice(rng, settings.status_weights),
            )
        )

    drafts.sort(key=lambda d: d.signup_at)
    ids = state.allocate_ids(ENTITY, count, POPULATION_BATCH_ID)

    return [
        Customer(
            customer_id=customer_id,
            first_name=d.first_name,
            last_name=d.last_name,
            email=d.email,
            phone_number=d.phone_number,
            email_verified=d.email_verified,
            phone_verified=d.phone_verified,
            gender=d.gender,
            date_of_birth=d.date_of_birth,
            city=d.city.city.city_name,
            state=d.city.city.state_region,
            country=d.city.country.country_name,
            country_code=d.city.city.country_code,
            city_id=d.city.city.city_id,
            neighborhood_id=d.neighborhood_id,
            signup_channel=d.signup_channel,
            signup_at=d.signup_at,
            customer_status=d.customer_status,
            created_at=d.signup_at,
            updated_at=d.signup_at,
        )
        for customer_id, d in zip(ids, drafts, strict=True)
    ]
