"""Generate synthetic customers linked to the reference geography.

Links:
    Customer.country_code -> Country
    Customer.city_id      -> City (and MarketLaunch: signup >= launch date)
    Customer.neighborhood_id -> Neighborhood (must belong to that city)
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Iterator
from zoneinfo import ZoneInfo

from faker import Faker

from chowdeck_intelligent_platform.data_generation.config import (
    GenerationConfig,
)
from chowdeck_intelligent_platform.data_generation.models import (
    City,
    Customer,
    Neighborhood,
)
from chowdeck_intelligent_platform.data_generation.reference_data import (
    ReferenceData,
)
from chowdeck_intelligent_platform.data_generation.state import (
    GenerationState,
)


# =============================================================================
# CONSTANTS
# =============================================================================

CUSTOMER_STEP = "customers"

SIGNUP_CHANNEL_WEIGHTS: dict[str, float] = {
    "mobile_app": 0.62,
    "web": 0.16,
    "referral": 0.10,
    "social": 0.07,
    "organic": 0.05,
}

CUSTOMER_STATUS_WEIGHTS: dict[str, float] = {
    "active": 0.86,
    "inactive": 0.08,
    "suspended": 0.01,
    "churned": 0.05,
}

GENDER_WEIGHTS: dict[str | None, float] = {
    "male": 0.48,
    "female": 0.50,
    "other": 0.01,
    None: 0.01,
}

COUNTRY_WEIGHTS: dict[str, float] = {
    "NG": 0.55,
    "GH": 0.14,
    "KE": 0.10,
    "ZA": 0.09,
    "RW": 0.06,
    "UG": 0.06,
}

# (min_age, max_age): weight. Age is measured at signup.
AGE_BUCKET_WEIGHTS: dict[tuple[int, int], float] = {
    (18, 24): 0.18,
    (25, 34): 0.42,
    (35, 44): 0.25,
    (45, 54): 0.10,
    (55, 70): 0.05,
}

FAKER_LOCALES: dict[str, str] = {
    "NG": "en_NG",
    "GH": "en_GH",
    "KE": "en_KE",
    "ZA": "en_ZA",
    "RW": "en_US",
    "UG": "en_US",
}

PHONE_PREFIXES: dict[str, str] = {
    "NG": "+234",
    "GH": "+233",
    "KE": "+254",
    "ZA": "+27",
    "RW": "+250",
    "UG": "+256",
}

# Digits after the country prefix.
PHONE_NATIONAL_LENGTH: dict[str, int] = {
    "NG": 10,
    "GH": 9,
    "KE": 9,
    "ZA": 9,
    "RW": 9,
    "UG": 9,
}

# Local-time hours with a higher chance of signups (lunch and evening).
PEAK_HOURS = frozenset({11, 12, 13, 14, 18, 19, 20, 21})
OFF_PEAK_ACCEPT_PROBABILITY = 0.35

# < 1 skews signups toward later dates (a growing platform).
SIGNUP_GROWTH_EXPONENT = 0.75


# =============================================================================
# CONTEXT
# =============================================================================


@dataclass(frozen=True, slots=True)
class CityContext:
    city: City
    neighborhoods: tuple[Neighborhood, ...]
    launch_at: datetime
    tzinfo: ZoneInfo


@dataclass(frozen=True, slots=True)
class CustomerGenerationContext:
    cities_by_country: dict[str, tuple[CityContext, ...]]
    country_names: dict[str, str]


@dataclass(frozen=True, slots=True)
class CustomerBatch:
    batch_number: int
    records: tuple[Customer, ...]
    first_customer_id: int | None
    last_customer_id: int | None


def _batch_size(config: GenerationConfig) -> int:
    """Use customer_batch_size when configured, else the generic batch_size."""

    size = getattr(config, "customer_batch_size", None) or config.batch_size

    if size <= 0:
        raise ValueError("Customer batch size must be greater than zero.")

    return size


# =============================================================================
# CONTEXT BUILDING
# =============================================================================


def build_customer_generation_context(
    reference_data: ReferenceData,
) -> CustomerGenerationContext:
    """Index reference data for customer generation.

    Customers are generated only against existing reference geography;
    city_id and neighborhood_id values are never invented.
    """

    neighborhoods_by_city: dict[int, list[Neighborhood]] = {}

    for neighborhood in reference_data.neighborhoods:
        neighborhoods_by_city.setdefault(
            neighborhood.city_id, []
        ).append(neighborhood)

    launches_by_city = {
        launch.city_id: launch
        for launch in reference_data.market_launches
        if launch.launch_status == "launched"
    }

    cities_by_country: dict[str, list[CityContext]] = {}

    for city in reference_data.cities:
        launch = launches_by_city.get(city.city_id)

        if launch is None:
            # Not launched: no customers can exist in this city.
            continue

        cities_by_country.setdefault(city.country_code, []).append(
            CityContext(
                city=city,
                neighborhoods=tuple(
                    neighborhoods_by_city.get(city.city_id, [])
                ),
                launch_at=datetime.combine(
                    launch.launch_date, time.min, tzinfo=UTC
                ),
                tzinfo=ZoneInfo(city.timezone),
            )
        )

    return CustomerGenerationContext(
        cities_by_country={
            code: tuple(cities)
            for code, cities in cities_by_country.items()
        },
        country_names={
            country.country_code: country.country_name
            for country in reference_data.countries
        },
    )


# =============================================================================
# DETERMINISTIC RANDOMNESS
# =============================================================================


def _stable_seed(*parts: object) -> int:
    """Seed that is stable across processes (unlike built-in hash())."""

    payload = "|".join(str(part) for part in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()

    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def _create_rng(
    config: GenerationConfig,
    batch_number: int,
) -> random.Random:
    return random.Random(
        _stable_seed(config.seed, CUSTOMER_STEP, "batch", batch_number)
    )


def _weighted_choice[T](
    rng: random.Random,
    weights: dict[T, float],
) -> T:
    return rng.choices(
        list(weights.keys()),
        weights=list(weights.values()),
        k=1,
    )[0]


# =============================================================================
# DATE GENERATION
# =============================================================================


def _years_before(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:  # Feb 29 -> Feb 28
        return value.replace(year=value.year - years, day=28)


def _random_date_of_birth(
    rng: random.Random,
    signup_at: datetime,
) -> date:
    """Pick a birth date so the customer's age at signup is in the bucket."""

    minimum, maximum = _weighted_choice(rng, AGE_BUCKET_WEIGHTS)
    age = rng.randint(minimum, maximum)

    reference = signup_at.date()

    latest = _years_before(reference, age)
    earliest = _years_before(reference, age + 1) + timedelta(days=1)

    return earliest + timedelta(
        days=rng.randint(0, (latest - earliest).days)
    )


def _random_signup_at(
    rng: random.Random,
    config: GenerationConfig,
    city_context: CityContext,
) -> datetime:
    """Signup inside [max(sim start, city launch), sim end].

    Biased toward later dates (growth) and toward local lunch/evening hours.
    """

    start = max(config.simulation_start, city_context.launch_at)
    end = config.simulation_end

    total_seconds = int((end - start).total_seconds())

    if total_seconds <= 0:
        return end

    candidate = start

    for _ in range(10):
        offset = int(
            total_seconds * (rng.random() ** SIGNUP_GROWTH_EXPONENT)
        )
        candidate = start + timedelta(seconds=offset)

        local_hour = candidate.astimezone(city_context.tzinfo).hour

        if local_hour in PEAK_HOURS:
            return candidate

        if rng.random() < OFF_PEAK_ACCEPT_PROBABILITY:
            return candidate

    return candidate


# =============================================================================
# FAKE IDENTITY / CONTACT DATA
# =============================================================================


def _create_faker(
    country_code: str,
    seed: int,
) -> Faker:
    locale = FAKER_LOCALES.get(country_code, "en_US")

    try:
        fake = Faker(locale)
    except (AttributeError, ImportError):
        fake = Faker("en_US")  # locale not shipped with this Faker version

    fake.seed_instance(seed)

    return fake


def _clean(name: str) -> str:
    return "".join(c.lower() for c in name if c.isalnum()) or "user"


def _generate_email(
    customer_id: int,
    first_name: str,
    last_name: str,
) -> str:
    return (
        f"{_clean(first_name)}.{_clean(last_name)}.{customer_id}"
        "@example.chowdeck.local"
    )


def _generate_phone_number(
    customer_id: int,
    country_code: str,
) -> str:
    prefix = PHONE_PREFIXES[country_code]
    length = PHONE_NATIONAL_LENGTH[country_code]

    if customer_id >= 10**length:
        raise ValueError(
            f"customer_id {customer_id} is too large to produce a unique "
            f"{length}-digit phone number for {country_code}."
        )

    # Deterministic and unique within the generated population.
    return f"{prefix}{customer_id:0{length}d}"


# =============================================================================
# GEOGRAPHY
# =============================================================================


def _choose_country(
    rng: random.Random,
    context: CustomerGenerationContext,
) -> str:
    """Choose a country by market weight; only launched countries qualify."""

    weights = {
        code: weight
        for code, weight in COUNTRY_WEIGHTS.items()
        if code in context.cities_by_country
    }

    if not weights:
        raise ValueError(
            "No configured customer countries exist in reference data."
        )

    return _weighted_choice(rng, weights)


def _choose_city(
    rng: random.Random,
    country_code: str,
    context: CustomerGenerationContext,
) -> CityContext:
    cities = context.cities_by_country.get(country_code, ())

    if not cities:
        raise ValueError(f"No cities configured for country {country_code!r}.")

    # Square-root scaling by neighborhood count: bigger cities get more
    # customers without one city dominating.
    weights = [max(len(c.neighborhoods), 1) ** 0.5 for c in cities]

    return rng.choices(cities, weights=weights, k=1)[0]


def _choose_neighborhood(
    rng: random.Random,
    city_context: CityContext,
) -> Neighborhood | None:
    if not city_context.neighborhoods:
        return None

    return rng.choice(city_context.neighborhoods)


# =============================================================================
# CUSTOMER RECORD
# =============================================================================


def _generate_customer_record(
    *,
    customer_id: int,
    batch_number: int,
    rng: random.Random,
    config: GenerationConfig,
    context: CustomerGenerationContext,
    fake_cache: dict[str, Faker],
) -> Customer:
    country_code = _choose_country(rng, context)
    city_context = _choose_city(rng, country_code, context)
    neighborhood = _choose_neighborhood(rng, city_context)

    if country_code not in fake_cache:
        fake_cache[country_code] = _create_faker(
            country_code,
            _stable_seed(
                config.seed, CUSTOMER_STEP, "faker", batch_number, country_code
            ),
        )

    fake = fake_cache[country_code]

    first_name = fake.first_name()
    last_name = fake.last_name()

    signup_at = _random_signup_at(rng, config, city_context)

    return Customer(
        customer_id=customer_id,
        first_name=first_name,
        last_name=last_name,
        email=_generate_email(customer_id, first_name, last_name),
        phone_number=_generate_phone_number(customer_id, country_code),
        email_verified=rng.random() < 0.91,
        phone_verified=rng.random() < 0.94,
        gender=_weighted_choice(rng, GENDER_WEIGHTS),
        date_of_birth=_random_date_of_birth(rng, signup_at),
        city=city_context.city.city_name,
        state=city_context.city.state_region,
        country=context.country_names.get(country_code, country_code),
        country_code=country_code,
        city_id=city_context.city.city_id,
        neighborhood_id=(
            neighborhood.neighborhood_id if neighborhood is not None else None
        ),
        signup_channel=_weighted_choice(rng, SIGNUP_CHANNEL_WEIGHTS),
        signup_at=signup_at,
        customer_status=_weighted_choice(rng, CUSTOMER_STATUS_WEIGHTS),
        created_at=signup_at,
        updated_at=signup_at,
    )


# =============================================================================
# SINGLE BATCH
# =============================================================================


def generate_customer_batch(
    config: GenerationConfig,
    state: GenerationState,
    context: CustomerGenerationContext,
    batch_number: int,
) -> CustomerBatch:
    """Generate one customer batch.

    The total is controlled by GenerationState so interrupted generation
    can resume. Keep the batch size constant across resumes.
    """

    if batch_number < 1:
        raise ValueError("batch_number must be >= 1")

    already_generated = state.generated_counts.get(CUSTOMER_STEP, 0)
    remaining = config.customer_count - already_generated

    if remaining <= 0:
        return CustomerBatch(batch_number, (), None, None)

    batch_size = min(_batch_size(config), remaining)

    ids = list(state.allocate_ids(CUSTOMER_STEP, batch_size))

    if len(ids) != batch_size:
        raise RuntimeError(
            f"allocate_ids returned {len(ids)} ids, expected {batch_size}."
        )

    rng = _create_rng(config, batch_number)
    fake_cache: dict[str, Faker] = {}

    records = tuple(
        _generate_customer_record(
            customer_id=customer_id,
            batch_number=batch_number,
            rng=rng,
            config=config,
            context=context,
            fake_cache=fake_cache,
        )
        for customer_id in ids
    )

    return CustomerBatch(
        batch_number=batch_number,
        records=records,
        first_customer_id=ids[0],
        last_customer_id=ids[-1],
    )


# =============================================================================
# BATCH ITERATOR
# =============================================================================


def generate_customer_batches(
    config: GenerationConfig,
    state: GenerationState,
    reference_data: ReferenceData,
) -> Iterator[CustomerBatch]:
    """Yield all remaining customer batches (resumable).

    configured total = 10,000, already generated = 4,000
    -> only the remaining 6,000 are generated.
    """

    context = build_customer_generation_context(reference_data)

    already_generated = state.generated_counts.get(CUSTOMER_STEP, 0)

    if already_generated >= config.customer_count:
        return

    batch_number = state.completed_batches.get(CUSTOMER_STEP, 0) + 1

    while already_generated < config.customer_count:
        batch = generate_customer_batch(
            config=config,
            state=state,
            context=context,
            batch_number=batch_number,
        )

        if not batch.records:
            break

        yield batch

        already_generated += len(batch.records)
        batch_number += 1


# =============================================================================
# PERSISTENCE / STATE
# =============================================================================


def mark_customer_batch_persisted(
    state: GenerationState,
    batch: CustomerBatch,
) -> None:
    """Call ONLY after the database/object-store write succeeds."""

    if not batch.records:
        return

    state.record_batch(
        entity=CUSTOMER_STEP,
        batch_number=batch.batch_number,
        record_count=len(batch.records),
        first_id=batch.first_customer_id,
        last_id=batch.last_customer_id,
    )

    state.save()


def mark_customers_complete(state: GenerationState) -> None:
    state.mark_step_completed(CUSTOMER_STEP)
    state.save()


# =============================================================================
# CONVENIENCE FUNCTION
# =============================================================================


def generate_customers(
    config: GenerationConfig,
    state: GenerationState,
    reference_data: ReferenceData,
) -> list[Customer]:
    """Generate all remaining customers in memory (SMALL/DEV only).

    For FULL/STRESS runs use generate_customer_batches() and persist each
    batch immediately.
    """

    records: list[Customer] = []

    for batch in generate_customer_batches(config, state, reference_data):
        records.extend(batch.records)

    return records