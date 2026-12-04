"""Customer reviews of restaurants and riders.

Rules (CHECKs, composite FKs, validation.py):
    * only on delivered or refunded orders, by the customer who placed it,
      and not before the order was completed;
    * a restaurant review names the order's restaurant; a rider review names
      the rider of the order's (delivered) delivery: FK (order_id, rider_id)
      -> deliveries;
    * at most one review of each type per order; rating 1..5.

Ratings come from a hidden per-restaurant / per-rider quality, minus a penalty
when the food arrived late or the order was refunded. So "late deliveries
get worse reviews" is a real pattern analysts can find.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime

from .distributions import make_rng
from .models import Review

P_RESTAURANT_REVIEW = 0.18
P_RESTAURANT_REVIEW_REFUNDED = 0.55
P_RIDER_REVIEW = 0.10
P_TEXT = 0.6

RESTAURANT_TEXT = {
    1: (
        "Terrible. Food was cold and wrong.",
        "Never again, very disappointed.",
        "Half of my order was missing.",
    ),
    2: ("Not great, portion was small.", "Food arrived cold.", "Too salty for me."),
    3: ("It was okay.", "Average, nothing special.", "Decent but took long."),
    4: ("Tasty and well packed.", "Good food, will order again.", "Nice portion size."),
    5: ("Absolutely delicious!", "Best in town, highly recommend.", "Perfect as always."),
}
RIDER_TEXT = {
    1: ("Rider was rude.", "Rider could not find my place and was rude."),
    2: ("Very late delivery.", "Rider did not call on arrival."),
    3: ("Delivery was fine.", "Okay service."),
    4: ("Polite rider, quick delivery.", "Good service."),
    5: ("Super fast and friendly!", "Excellent rider, very professional."),
}


@dataclass(frozen=True, slots=True)
class ReviewPlan:
    review_type: str  # restaurant | rider
    target_id: int
    rating: int
    text: str | None
    review_at: datetime


class QualityBook:
    """Stable hidden quality per restaurant / rider, derived from the seed."""

    def __init__(self, seed: int) -> None:
        self.seed = seed
        self._cache: dict[tuple[str, int], float] = {}

    def quality(self, kind: str, entity_id: int) -> float:
        key = (kind, entity_id)
        if key not in self._cache:
            rng = make_rng(self.seed, "quality", kind, entity_id)
            self._cache[key] = min(4.95, max(2.4, rng.gauss(4.1, 0.5)))
        return self._cache[key]


def rating(rng: random.Random, quality: float, penalty: float) -> int:
    return max(1, min(5, round(rng.gauss(quality - penalty, 0.75))))


def text_for(rng: random.Random, kind: str, stars: int) -> str | None:
    if rng.random() >= P_TEXT:
        return None
    return rng.choice((RESTAURANT_TEXT if kind == "restaurant" else RIDER_TEXT)[stars])


def build_reviews(
    order_id: int, customer_id: int, plans: list[ReviewPlan], ids: range | list[int]
) -> list[Review]:
    return [
        Review(
            review_id=review_id,
            order_id=order_id,
            customer_id=customer_id,
            review_type=plan.review_type,
            restaurant_id=plan.target_id if plan.review_type == "restaurant" else None,
            rider_id=plan.target_id if plan.review_type == "rider" else None,
            rating=plan.rating,
            review_text=plan.text,
            review_at=plan.review_at,
            created_at=plan.review_at,
            updated_at=plan.review_at,
        )
        for review_id, plan in zip(ids, plans, strict=True)
    ]
