"""Generate synthetic customer addresses linked to customers and geography.

Links:
    CustomerAddress.customer_id      -> Customer
    CustomerAddress.neighborhood_id  -> Neighborhood (same city as customer)
    CustomerAddress.city/state/country(+code) copied from the Customer
    CustomerAddress.latitude/longitude derived from the Neighborhood
    Exactly one default address per customer (the first, a "home" address).
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterator, Sequence

from chowdeck_intelligent_platform.data_generation.config import (
    GenerationConfig,
)
from chowdeck_intelligent_platform.data_generation.models import (
    City,
    Customer,
    CustomerAddress,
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

CUSTOMER_ADDRESS_STEP = "customer_addresses"

COORDINATE_PRECISION = Decimal("0.000001")

# ~0.002 degrees is roughly 200m: keeps addresses near their neighborhood.
COORDINATE_JITTER = 0.002

DEFAULT_ADDRESS_COUNT_WEIGHTS: tuple[tuple[int, float], ...] = (
    (1, 0.78),
    (2, 0.18),
    (3, 0.04),
)

# Secondary address types (the first address is always "home").
SECONDARY_TYPE_WEIGHTS: dict[str, float] = {
    "work": 0.20,
    "other": 0.10,
}

# Chance a non-home address is in a different neighborhood of the same city.
OTHER_NEIGHBORHOOD_PROBABILITY = 0.65
SECOND_LINE_PROBABILITY = 0.30

STREET_NAMES: dict[str, tuple[str, ...]] = {
    "NG": ("Adeola", "Awolowo", "Admiralty", "Allen", "Opebi", "Bode Thomas",
           "Adetokunbo Ademola", "Aminu Kano", "Herbert Macaulay", "Ogunlana"),
    "GH": ("Oxford", "Liberation", "Independence", "Ring Road", "Cantonments",
           "Spintex", "Labone", "Nsawam", "Kwame Nkrumah", "Airport"),
    "KE": ("Ngong", "Argwings Kodhek", "Waiyaki", "Thika", "Lenana",
           "Mombasa", "Ngara", "Gitanga", "Muthaiga", "Kiambu"),
    "ZA": ("Jan Smuts", "Oxford", "Main", "Bree", "Long", "Kloof",
           "Rivonia", "Grayston", "Church", "Beach"),
    "RW": ("KG 7", "KN 3", "KG 11", "KN 5", "KG 9", "KK 15",
           "KG 17", "KN 2", "KK 31", "KG 2"),
    "UG": ("Kampala", "Jinja", "Entebbe", "Bukoto", "Acacia", "Kira",
           "Ntinda", "Bombo", "Luthuli", "Lugogo"),
}

STREET_SUFFIXES: tuple[str, ...] = (
    "Street", "Road", "Close", "Avenue", "Crescent",
)

LANDMARK_TARGETS: tuple[str, ...] = (
    "the petrol station", "the primary school", "the main market",
    "the bank", "the church", "the mosque", "the supermarket",
    "the police station", "the pharmacy", "the roundabout",
)
LANDMARK_PREPOSITIONS: tuple[str, ...] = ("Near", "Opposite", "Beside")


# =============================================================================
# CONTEXT
# =============================================================================


@dataclass(frozen=True, slots=True)
class CustomerAddressGenerationContext:
    cities_by_id: dict[int, City]
    neighborhoods_by_id: dict[int, Neighborhood]
    neighborhoods_by_city: dict[int, tuple[Neighborhood, ...]]


@dataclass(frozen=True, slots=True)
class CustomerAddressBatch:
    batch_number: int
    records: tuple[CustomerAddress, ...]
    first_address_id: int | None
    last_address_id: int | None


def build_customer_address_generation_context(
    reference_data: ReferenceData,
) -> CustomerAddressGenerationContext:
    """Build lookup structures used during address generation."""

    by_city: dict[int, list[Neighborhood]] = {}

    for neighborhood in reference_data.neighborhoods:
        by_city.setdefault(neighborhood.city_id, []).append(neighborhood)

    return CustomerAddressGenerationContext(
        cities_by_id={c.city_id: c for c in reference_data.cities},
        neighborhoods_by_id={
            n.neighborhood_id: n for n in reference_data.neighborhoods
        },
        neighborhoods_by_city={
            city_id: tuple(items) for city_id, items in by_city.items()
        },
    )


# =============================================================================
# DETERMINISTIC RANDOMNESS
# =============================================================================


def _stable_seed(*parts: object) -> int:
    """Seed that is stable across Python processes."""

    payload = "|".join(str(part) for part in parts).encode("utf-8")
    digest = hashlib.sha256(payload).digest()

    return int.from_bytes(digest[:8], byteorder="big", signed=False)


def _create_rng(
    config: GenerationConfig,
    customer_id: int,
) -> random.Random:
    """One RNG per customer.

    Seeded on customer_id only (not batch number), so changing the batch
    size never changes a customer's addresses.
    """

    return random.Random(
        _stable_seed(config.seed, CUSTOMER_ADDRESS_STEP, customer_id)
    )


# =============================================================================
# ADDRESS PIECES
# =============================================================================


def _choose_address_count(
    rng: random.Random,
    max_addresses: int,
) -> int:
    allowed = [
        (count, weight)
        for count, weight in DEFAULT_ADDRESS_COUNT_WEIGHTS
        if count <= max_addresses
    ]

    if not allowed:
        return 1

    return rng.choices(
        [count for count, _ in allowed],
        weights=[weight for _, weight in allowed],
        k=1,
    )[0]


def _address_types(rng: random.Random, count: int) -> list[str]:
    """First address is home; the rest are distinct work/other types."""

    types = ["home"]
    remaining = dict(SECONDARY_TYPE_WEIGHTS)

    while len(types) < count and remaining:
        choice = rng.choices(
            list(remaining), weights=list(remaining.values()), k=1
        )[0]
        types.append(choice)
        del remaining[choice]

    # Defensive: only reachable if max_addresses grows beyond 3.
    while len(types) < count:
        types.append("other")

    return types


def _street_address(
    rng: random.Random,
    country_code: str,
) -> tuple[str, str | None]:
    streets = STREET_NAMES.get(country_code, STREET_NAMES["NG"])
    number = rng.randint(1, 120)
    street = rng.choice(streets)

    if country_code == "RW":  # Kigali uses KG/KN street codes
        line_1 = f"{number} {street} St"
    else:
        line_1 = f"{number} {street} {rng.choice(STREET_SUFFIXES)}"

    line_2: str | None = None

    if rng.random() < SECOND_LINE_PROBABILITY:
        line_2 = rng.choice(
            (
                f"Flat {rng.randint(1, 20)}",
                f"Apartment {rng.randint(1, 40)}",
                f"Block {rng.choice('ABCDEF')}, Flat {rng.randint(1, 12)}",
            )
        )

    return line_1, line_2


def _landmark(rng: random.Random) -> str:
    return (
        f"{rng.choice(LANDMARK_PREPOSITIONS)} "
        f"{rng.choice(LANDMARK_TARGETS)}"
    )


def _postal_code(rng: random.Random, country_code: str) -> str | None:
    """Synthetic postal codes. Rwanda and Uganda have no postal system."""

    match country_code:
        case "NG":
            return f"{rng.randint(100001, 999999)}"
        case "GH":
            return (
                f"G{rng.choice('ABCDEFGHJK')}-"
                f"{rng.randint(100, 999)}-{rng.randint(1000, 9999)}"
            )
        case "KE":
            return f"{rng.randint(100, 999):03d}00"
        case "ZA":
            return f"{rng.randint(1000, 9999)}"
        case _:
            return None


def _jittered_coordinate(
    rng: random.Random,
    base: Decimal | None,
) -> Decimal | None:
    if base is None:
        return None

    jitter = Decimal(f"{rng.uniform(-COORDINATE_JITTER, COORDINATE_JITTER):.6f}")

    return (base + jitter).quantize(
        COORDINATE_PRECISION, rounding=ROUND_HALF_UP
    )


def _choose_neighborhood(
    rng: random.Random,
    context: CustomerAddressGenerationContext,
    customer: Customer,
    home: Neighborhood | None,
    address_number: int,
) -> Neighborhood | None:
    """Home uses the customer's neighborhood; others may be elsewhere in
    the same city."""

    if address_number == 1:
        return home

    candidates = [
        n
        for n in context.neighborhoods_by_city.get(customer.city_id, ())
        if home is None or n.neighborhood_id != home.neighborhood_id
    ]

    if candidates and rng.random() < OTHER_NEIGHBORHOOD_PROBABILITY:
        return rng.choice(candidates)

    return home


# =============================================================================
# CUSTOMER VALIDATION
# =============================================================================


def _resolve_home_neighborhood(
    context: CustomerAddressGenerationContext,
    customer: Customer,
) -> Neighborhood | None:
    if customer.city_id not in context.cities_by_id:
        raise ValueError(
            f"Customer {customer.customer_id} references unknown "
            f"city_id={customer.city_id}."
        )

    if customer.neighborhood_id is None:
        return None

    neighborhood = context.neighborhoods_by_id.get(customer.neighborhood_id)

    if neighborhood is None:
        raise ValueError(
            f"Customer {customer.customer_id} references unknown "
            f"neighborhood_id={customer.neighborhood_id}."
        )

    if neighborhood.city_id != customer.city_id:
        raise ValueError(
            f"Customer {customer.customer_id}: neighborhood "
            f"{neighborhood.neighborhood_id} is not in city "
            f"{customer.city_id}."
        )

    return neighborhood


# =============================================================================
# SINGLE ADDRESS
# =============================================================================


def _build_address(
    *,
    config: GenerationConfig,
    context: CustomerAddressGenerationContext,
    customer: Customer,
    home: Neighborhood | None,
    rng: random.Random,
    address_id: int,
    address_number: int,
    address_type: str,
) -> CustomerAddress:
    neighborhood = _choose_neighborhood(
        rng, context, customer, home, address_number
    )

    line_1, line_2 = _street_address(rng, customer.country_code)

    if address_number == 1:
        # Default address is created right after signup.
        created_at = customer.created_at + timedelta(
            seconds=rng.randint(30, 900)
        )
    else:
        created_at = customer.created_at + timedelta(
            days=rng.randint(1, 120),
            seconds=rng.randint(0, 86_399),
        )

    created_at = min(created_at, config.simulation_end)

    return CustomerAddress(
        customer_address_id=address_id,
        customer_id=customer.customer_id,
        address_type=address_type,
        address_line_1=line_1,
        address_line_2=line_2,
        landmark=_landmark(rng),
        city=customer.city,
        state=customer.state,
        country=customer.country,
        country_code=customer.country_code,
        postal_code=_postal_code(rng, customer.country_code),
        neighborhood_id=(
            neighborhood.neighborhood_id if neighborhood is not None else None
        ),
        latitude=_jittered_coordinate(
            rng, neighborhood.latitude if neighborhood else None
        ),
        longitude=_jittered_coordinate(
            rng, neighborhood.longitude if neighborhood else None
        ),
        is_default=address_number == 1,
        address_status="active",
        created_at=created_at,
        updated_at=created_at,
    )


# =============================================================================
# BATCH GENERATION
# =============================================================================


def generate_customer_address_batch(
    config: GenerationConfig,
    state: GenerationState,
    context: CustomerAddressGenerationContext,
    customers: Sequence[Customer],
    batch_number: int,
) -> CustomerAddressBatch:
    """Generate addresses for one batch of existing customers.

    Pass 1 decides each customer's address count (so IDs can be allocated
    in one call). Pass 2 builds the records.
    """

    plans: list[
        tuple[Customer, Neighborhood | None, random.Random, list[str]]
    ] = []

    for customer in customers:
        home = _resolve_home_neighborhood(context, customer)
        rng = _create_rng(config, customer.customer_id)

        count = _choose_address_count(rng, config.max_addresses_per_customer)

        plans.append((customer, home, rng, _address_types(rng, count)))

    total = sum(len(types) for *_, types in plans)

    if total == 0:
        return CustomerAddressBatch(batch_number, (), None, None)

    ids = list(state.allocate_ids(CUSTOMER_ADDRESS_STEP, total))

    if len(ids) != total:
        raise RuntimeError(
            f"allocate_ids returned {len(ids)} ids, expected {total}."
        )

    id_iter = iter(ids)
    records: list[CustomerAddress] = []

    for customer, home, rng, types in plans:
        for address_number, address_type in enumerate(types, start=1):
            records.append(
                _build_address(
                    config=config,
                    context=context,
                    customer=customer,
                    home=home,
                    rng=rng,
                    address_id=next(id_iter),
                    address_number=address_number,
                    address_type=address_type,
                )
            )

    return CustomerAddressBatch(
        batch_number=batch_number,
        records=tuple(records),
        first_address_id=records[0].customer_address_id,
        last_address_id=records[-1].customer_address_id,
    )


def _batch_size(config: GenerationConfig, override: int | None) -> int:
    size = override or config.customer_batch_size

    if size <= 0:
        raise ValueError("batch_size must be greater than zero")

    return size


def generate_customer_address_batches(
    config: GenerationConfig,
    state: GenerationState,
    context: CustomerAddressGenerationContext,
    customers: Sequence[Customer],
    batch_size: int | None = None,
) -> Iterator[CustomerAddressBatch]:
    """Generate customer-address batches (resumable).

    Customers are the source of truth. On resume, customers covered by
    already-completed batches are skipped, so keep the batch size and the
    customer ordering constant between runs.
    """

    size = _batch_size(config, batch_size)

    if not customers:
        return

    completed = state.completed_batches.get(CUSTOMER_ADDRESS_STEP, 0)
    start_index = completed * size
    batch_number = completed + 1

    while start_index < len(customers):
        end_index = min(start_index + size, len(customers))

        yield generate_customer_address_batch(
            config=config,
            state=state,
            context=context,
            customers=customers[start_index:end_index],
            batch_number=batch_number,
        )

        start_index = end_index
        batch_number += 1


# =============================================================================
# PERSISTENCE / STATE
# =============================================================================


def mark_customer_address_batch_persisted(
    state: GenerationState,
    batch: CustomerAddressBatch,
) -> None:
    """Call ONLY after the batch has been persisted successfully."""

    if not batch.records:
        return

    state.record_batch(
        entity=CUSTOMER_ADDRESS_STEP,
        batch_number=batch.batch_number,
        record_count=len(batch.records),
        first_id=batch.first_address_id,
        last_id=batch.last_address_id,
    )

    state.save()


def mark_customer_addresses_complete(state: GenerationState) -> None:
    state.mark_step_completed(CUSTOMER_ADDRESS_STEP)
    state.save()


# =============================================================================
# ENTRY POINT
# =============================================================================


def generate_customer_addresses(
    config: GenerationConfig,
    state: GenerationState,
    reference_data: ReferenceData,
    customers: Sequence[Customer],
) -> Iterator[CustomerAddressBatch]:
    """Canonical customer-address entry point.

    The caller persists each yielded batch, then calls
    mark_customer_address_batch_persisted().
    """

    if not customers:
        return

    context = build_customer_address_generation_context(reference_data)

    yield from generate_customer_address_batches(
        config=config,
        state=state,
        context=context,
        customers=customers,
        batch_size=_batch_size(config, None),
    )