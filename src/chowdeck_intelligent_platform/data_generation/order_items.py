"""Basket building and order-item rows.

Rules (CHECKs chk_order_items_* and validation.py):
    subtotal = quantity * unit_price, total = subtotal - discount,
    0 <= discount <= subtotal, the menu item belongs to the order's restaurant,
    and the order's subtotal equals the sum of its item subtotals.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .distributions import money
from .models import MenuItem, OrderItem

ITEM_DISCOUNT_RATE = Decimal("0.10")
P_ITEM_DISCOUNT = 0.04
DISTINCT_ITEM_WEIGHTS = (0.56, 0.29, 0.11, 0.04)  # 1, 2, 3, 4 different dishes
QUANTITY_WEIGHTS = (0.83, 0.14, 0.03)  # 1, 2, 3 of a dish
INSTRUCTIONS = (
    "No pepper please",
    "Extra spicy",
    "No onions",
    "Sauce on the side",
    "Well done please",
    "Less salt",
    "Add extra sauce",
    "No ice in the drink",
)


@dataclass(frozen=True, slots=True)
class BasketLine:
    menu_item: MenuItem
    quantity: int
    subtotal: Decimal
    discount: Decimal
    instructions: str | None


class Menu:
    """A restaurant's orderable items with popularity weights (Zipf-like:
    the first few dishes on a menu sell far more than the rest)."""

    __slots__ = ("items", "weights")

    def __init__(self, items: Sequence[MenuItem], rng: random.Random) -> None:
        available = [item for item in items if item.is_available] or list(items)
        rng.shuffle(available)
        self.items = available
        self.weights = [1.0 / (rank + 1) ** 0.9 for rank in range(len(available))]


def choose_basket(rng: random.Random, menu: Menu) -> list[BasketLine]:
    distinct = rng.choices(range(1, 5), weights=DISTINCT_ITEM_WEIGHTS, k=1)[0]
    distinct = min(distinct, len(menu.items))
    chosen: list[MenuItem] = []
    while len(chosen) < distinct:
        item = rng.choices(menu.items, weights=menu.weights, k=1)[0]
        if item not in chosen:
            chosen.append(item)

    lines = []
    for item in chosen:
        quantity = rng.choices((1, 2, 3), weights=QUANTITY_WEIGHTS, k=1)[0]
        subtotal = item.price * quantity
        discount = (
            money(subtotal * ITEM_DISCOUNT_RATE) if rng.random() < P_ITEM_DISCOUNT else money(0)
        )
        lines.append(
            BasketLine(
                menu_item=item,
                quantity=quantity,
                subtotal=subtotal,
                discount=discount,
                instructions=rng.choice(INSTRUCTIONS) if rng.random() < 0.08 else None,
            )
        )
    return lines


def build_order_items(
    order_id: int, lines: Sequence[BasketLine], ids: Sequence[int], created_at: datetime
) -> list[OrderItem]:
    return [
        OrderItem(
            order_item_id=item_id,
            order_id=order_id,
            menu_item_id=line.menu_item.menu_item_id,
            item_name=line.menu_item.item_name,
            quantity=line.quantity,
            discount_amount=line.discount,
            unit_price=line.menu_item.price,
            subtotal=line.subtotal,
            total_amount=line.subtotal - line.discount,
            special_instructions=line.instructions,
            created_at=created_at,
            updated_at=created_at,
        )
        for item_id, line in zip(ids, lines, strict=True)
    ]
