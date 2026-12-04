"""Generate menu items for every restaurant.

The configured total (``volumes.menu_items``) is split across restaurants with
some spread: premium kitchens list more. Each menu mixes the cuisine's dishes,
their size/combo variants and a few drinks and sides. Prices are written in
NGN and converted to the restaurant's currency with realistic rounding.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from .catalog import DISHES, PRICE_SCALES, SIDE_DISHES, VARIANTS
from .config import GenerationConfig
from .distributions import make_rng, round_to_step, split_total
from .models import MenuItem, Restaurant
from .state import GenerationState

ENTITY = "menu_items"
POPULATION_BATCH_ID = "population"

TIER_MENU_SIZE = {"standard": 1.0, "premium": 1.3, "enterprise": 1.5}
TIER_PRICE = {"standard": 1.0, "premium": 1.3, "enterprise": 1.05}


def _candidates(rng, cuisine: str) -> list[tuple[str, str, float]]:
    """(name, category, price in NGN) in the order a menu would grow."""
    dishes = list(DISHES.get(cuisine, DISHES["other"]))
    rng.shuffle(dishes)
    sides = list(SIDE_DISHES)
    rng.shuffle(sides)

    items: list[tuple[str, str, float]] = [(n, c, float(p)) for n, c, p in sides[:3]]
    for suffix, multiplier in VARIANTS:
        for name, category, price in dishes:
            label = f"{name} ({suffix})" if suffix else name
            items.append((label, category, price * multiplier))
    items.extend((n, c, float(p)) for n, c, p in sides[3:])
    return items


def generate_menu_items(
    config: GenerationConfig,
    state: GenerationState,
    restaurants: Sequence[Restaurant],
) -> list[MenuItem]:
    """All menu items, ordered by menu_item_id (= creation order)."""
    if not restaurants:
        return []

    rng = make_rng(config.seed, ENTITY)
    weights = [TIER_MENU_SIZE[r.restaurant_tier] * rng.uniform(0.6, 1.4) for r in restaurants]
    sizes = split_total(config.volumes.menu_items, weights)

    drafts: list[dict] = []
    for restaurant, size in zip(restaurants, sizes, strict=True):
        scale = PRICE_SCALES[restaurant.country_code]
        tier_price = TIER_PRICE[restaurant.restaurant_tier]
        candidates = _candidates(rng, restaurant.cuisine_type)
        for name, category, ngn_price in candidates[: max(1, size)]:
            created_at = restaurant.created_at + timedelta(minutes=rng.randint(5, 90))
            drafts.append(
                {
                    "restaurant_id": restaurant.restaurant_id,
                    "item_name": name,
                    "description": f"{name} prepared fresh to order.",
                    "category": category,
                    "price": round_to_step(
                        ngn_price * tier_price * rng.uniform(0.85, 1.2) * scale.factor,
                        scale.step,
                    ),
                    "image_url": None,
                    "preparation_time_minutes": rng.randint(5, 40),
                    "calories": rng.randint(80, 1400) if rng.random() < 0.7 else None,
                    "is_available": rng.random() < 0.94,
                    "created_at": created_at,
                    "updated_at": created_at,
                }
            )

    drafts.sort(key=lambda d: (d["created_at"], d["restaurant_id"]))
    ids = state.allocate_ids(ENTITY, len(drafts), POPULATION_BATCH_ID)
    items = []
    for menu_item_id, draft in zip(ids, drafts, strict=True):
        draft["image_url"] = f"https://cdn.example.com/menu/{menu_item_id}.jpg"
        items.append(MenuItem(menu_item_id=menu_item_id, **draft))
    return items
