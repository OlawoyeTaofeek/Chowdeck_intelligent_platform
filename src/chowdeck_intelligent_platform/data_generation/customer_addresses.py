"""Generate customers' saved delivery addresses.

Rules (database + validation.py):
    * (customer_address_id, customer_id) is what orders reference, so an order
      can only use an address of its own customer.
    * (neighborhood_id, city_id) -> neighborhoods: the neighborhood is in the
      address's city. Addresses are always in the customer's city.
    * Exactly one active default address per customer: the first ("home") one,
      saved minutes after signup. Extra addresses ("work", "other") are saved
      days or weeks later, and only if that is still inside the simulation.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from .config import GenerationConfig
from .distributions import make_rng, weighted_choice
from .geography import World, landmark, scatter, street_address
from .models import Customer, CustomerAddress
from .state import GenerationState

ENTITY = "customer_addresses"
POPULATION_BATCH_ID = "population"

SECONDARY_LABELS = (("work", 0.65), ("other", 0.35))


def generate_customer_addresses(
    config: GenerationConfig,
    world: World,
    state: GenerationState,
    customers: Sequence[Customer],
) -> list[CustomerAddress]:
    """All saved addresses, ordered by customer_address_id (= creation order)."""
    if not customers:
        return []

    settings = config.addresses
    rng = make_rng(config.seed, ENTITY)
    end = config.simulation_end
    drafts: list[dict] = []

    for customer in customers:
        city = world.city_by_id[customer.city_id]
        hoods = city.neighborhoods
        home = (
            world.neighborhood_by_id[customer.neighborhood_id]
            if customer.neighborhood_id is not None
            else rng.choice(hoods)
        )
        wanted = weighted_choice(rng, settings.addresses_per_customer_weights)
        wanted = min(wanted, settings.max_addresses_per_customer)

        labels = ["home"]
        while len(labels) < wanted:
            label = weighted_choice(rng, SECONDARY_LABELS)
            labels.append(label if label not in labels else "other")

        for number, label in enumerate(labels):
            if number == 0:
                created_at = customer.signup_at + timedelta(seconds=rng.randint(30, 900))
                neighborhood = home
            else:
                created_at = customer.signup_at + timedelta(
                    days=rng.randint(1, 120), seconds=rng.randrange(86_400)
                )
                neighborhood = rng.choice(hoods) if rng.random() < 0.65 else home
            if created_at >= end:
                continue

            line = street_address(rng, customer.country_code, neighborhood.neighborhood_name)
            if rng.random() < settings.p_flat_prefix:
                line = f"Flat {rng.randint(1, 24)}, {line}"
            latitude, longitude = scatter(
                rng, neighborhood.latitude, neighborhood.longitude, settings.max_offset_km
            )
            drafts.append(
                {
                    "customer_id": customer.customer_id,
                    "label": label,
                    "address_line": line,
                    "landmark": landmark(rng) if rng.random() < settings.p_landmark else None,
                    "city_id": customer.city_id,
                    "neighborhood_id": neighborhood.neighborhood_id,
                    "latitude": latitude,
                    "longitude": longitude,
                    "is_default": number == 0,
                    "is_active": True,
                    "created_at": created_at,
                    "updated_at": created_at,
                }
            )

    drafts.sort(key=lambda d: (d["created_at"], d["customer_id"]))
    ids = state.allocate_ids(ENTITY, len(drafts), POPULATION_BATCH_ID)
    return [
        CustomerAddress(customer_address_id=address_id, **draft)
        for address_id, draft in zip(ids, drafts, strict=True)
    ]


def addresses_by_customer(
    addresses: Sequence[CustomerAddress],
) -> dict[int, list[CustomerAddress]]:
    """customer_id -> addresses, default first, then by creation time."""
    grouped: dict[int, list[CustomerAddress]] = {}
    for address in addresses:
        grouped.setdefault(address.customer_id, []).append(address)
    for items in grouped.values():
        items.sort(key=lambda a: (not a.is_default, a.created_at))
    return grouped


def usable_addresses(addresses: Sequence[CustomerAddress], at: datetime) -> list[CustomerAddress]:
    return [a for a in addresses if a.is_active and a.created_at <= at]
