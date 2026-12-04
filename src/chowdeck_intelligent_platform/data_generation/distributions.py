"""Deterministic randomness and the statistical shapes used by every generator.

Determinism rule: never use the global ``random`` module. Every stream comes
from ``make_rng(seed, *labels)``, a seed derived with SHA-256 so it is stable
across Python processes and versions (unlike ``hash()``). The same labels
always give the same stream, so each entity / batch can be regenerated on its
own, e.g. when a crashed run resumes.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import math
import random
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TypeVar

T = TypeVar("T")

CENT = Decimal("0.01")

# Relative order volume per local hour (0..23): quiet nights, a lunch peak and
# a bigger dinner peak. Used for order times; signups use a flatter curve.
ORDER_HOUR_WEIGHTS: tuple[float, ...] = (
    0.6,
    0.3,
    0.15,
    0.1,
    0.1,
    0.2,  # 00-05
    0.6,
    1.4,
    2.4,
    2.6,
    2.8,
    4.2,  # 06-11
    6.5,
    7.0,
    5.2,
    3.6,
    3.4,
    4.6,  # 12-17
    7.2,
    8.4,
    8.0,
    6.2,
    3.8,
    1.8,  # 18-23
)
SIGNUP_HOUR_WEIGHTS: tuple[float, ...] = (
    0.4,
    0.2,
    0.1,
    0.1,
    0.1,
    0.2,
    0.6,
    1.2,
    1.8,
    2.0,
    2.2,
    2.6,
    3.0,
    3.0,
    2.6,
    2.4,
    2.4,
    2.8,
    3.4,
    3.8,
    3.8,
    3.2,
    2.0,
    1.0,
)
# Monday=0 .. Sunday=6: weekends order more.
WEEKDAY_WEIGHTS: tuple[float, ...] = (0.92, 0.90, 0.94, 0.98, 1.15, 1.22, 1.10)


def stable_seed(*parts: object) -> int:
    payload = "|".join(str(part) for part in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def make_rng(seed: int, *labels: object) -> random.Random:
    """An independent, reproducible random stream for (seed, labels)."""
    return random.Random(stable_seed(seed, *labels))


def weighted_choice(rng: random.Random, pairs: Sequence[tuple[T, float]]) -> T:
    """Pick a value from ``(value, weight)`` pairs."""
    values = [value for value, _ in pairs]
    weights = [weight for _, weight in pairs]
    return rng.choices(values, weights=weights, k=1)[0]


def money(value: Decimal | float) -> Decimal:
    """Round to 2 decimal places, half-up (what the database stores)."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def round_to_step(value: float, step: Decimal) -> Decimal:
    """Round a price to a realistic step (e.g. NGN 50, GHS 0.50) as a 2-dp Decimal."""
    steps = max(1, round(Decimal(str(value)) / step))
    return money(steps * step)


def split_total(total: int, weights: Sequence[float]) -> list[int]:
    """Split ``total`` into integer parts proportional to ``weights`` (largest remainder).

    The parts always add up to exactly ``total``.
    """
    if total < 0:
        raise ValueError("total must not be negative")
    weight_sum = sum(weights)
    if not weights or weight_sum <= 0:
        raise ValueError("weights need a positive total")
    raw = [total * w / weight_sum for w in weights]
    parts = [math.floor(x) for x in raw]
    short = total - sum(parts)
    by_remainder = sorted(range(len(raw)), key=lambda i: raw[i] - parts[i], reverse=True)
    for i in by_remainder[:short]:
        parts[i] += 1
    return parts


def growth_weights(count: int, growth: float) -> list[float]:
    """Linear ramp: the last period is (1 + growth) times the first."""
    if count == 1:
        return [1.0]
    return [1.0 + growth * i / (count - 1) for i in range(count)]


def sample_growth_fraction(rng: random.Random, growth: float) -> float:
    """A point in [0, 1) whose density rises linearly to (1 + growth)x.

    Inverse CDF of f(x) proportional to 1 + growth * x. growth = 0 is uniform.
    """
    u = rng.random()
    if growth <= 0:
        return u
    x = (-1.0 + math.sqrt(1.0 + 2.0 * growth * u * (1.0 + growth / 2.0))) / growth
    return min(x, 0.999_999)


def sample_time_between(
    rng: random.Random,
    start: datetime,
    end: datetime,
    *,
    growth: float = 0.0,
    hour_weights: Sequence[float] | None = None,
    utc_offset_hours: int = 1,
) -> datetime:
    """A timestamp in ``[start, end)``.

    The day follows the growth curve; within the day the local hour follows
    ``hour_weights`` (local = UTC + ``utc_offset_hours``; most simulated
    markets are UTC+0..UTC+3, so a single offset keeps peaks in the right place).
    """
    span = (end - start).total_seconds()
    if span <= 0:
        raise ValueError("end must be after start")
    if hour_weights is None or span < 2 * 86_400:
        return start + timedelta(seconds=span * sample_growth_fraction(rng, growth))

    day_start = start + timedelta(seconds=span * sample_growth_fraction(rng, growth))
    day_start = day_start.replace(hour=0, minute=0, second=0, microsecond=0)
    local_hour = rng.choices(range(24), weights=hour_weights, k=1)[0]
    moment = day_start + timedelta(hours=local_hour - utc_offset_hours, seconds=rng.randrange(3600))
    # Clamp into the window (the first/last day may be partial).
    if moment < start:
        moment = start + timedelta(seconds=rng.randrange(max(1, int(min(span, 3600)))))
    if moment >= end:
        moment = end - timedelta(seconds=1 + rng.randrange(max(1, int(min(span, 3600)))))
    return moment


def pick_weighted_day(rng: random.Random, start: datetime, days: int) -> datetime:
    """Midnight of one of ``days`` days from ``start``, weekends weighted up."""
    weights = [WEEKDAY_WEIGHTS[(start + timedelta(days=d)).weekday()] for d in range(days)]
    offset = rng.choices(range(days), weights=weights, k=1)[0]
    return start + timedelta(days=offset)


def activity_weight(rng: random.Random, *, alpha: float = 1.6, cap: float = 40.0) -> float:
    """Heavy-tailed activity: most users order rarely, a few order a lot (Pareto)."""
    return min(rng.paretovariate(alpha), cap)


class TimedPool:
    """Items that become eligible at a point in time, picked by weight.

    Items are sorted by ``eligible_at``; picking at time ``t`` only considers
    items eligible at or before ``t``. Cumulative weights make each pick
    O(log n), which matters when choosing among millions of customers.
    """

    __slots__ = ("_cumulative", "_items", "_times")

    def __init__(self, entries: Sequence[tuple[datetime, float, T]]) -> None:
        ordered = sorted(entries, key=lambda e: e[0])
        self._times = [e[0] for e in ordered]
        self._items = [e[2] for e in ordered]
        self._cumulative = list(itertools.accumulate(e[1] for e in ordered))

    def __len__(self) -> int:
        return len(self._items)

    def eligible_count(self, at: datetime) -> int:
        return bisect.bisect_right(self._times, at)

    def pick(self, rng: random.Random, at: datetime) -> T | None:
        n = self.eligible_count(at)
        if n == 0:
            return None
        target = rng.random() * self._cumulative[n - 1]
        return self._items[min(bisect.bisect_right(self._cumulative, target, 0, n), n - 1)]
