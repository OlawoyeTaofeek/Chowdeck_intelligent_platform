"""Payment attempts for an order.

Rules (CHECKs chk_payments_*, uq_payments_one_paid_per_order, validation.py):
    * currency = the order's currency; attempts are numbered 1, 2, 3...
    * at most one successful / refunded / partially refunded attempt per order;
    * paid_at is set for successful and refunded attempts; failure_reason only
      on failed ones; refunded_amount is 0, the full amount ("refunded") or
      strictly in between ("partially_refunded"), with refunded_at to match.

Prepaid methods (card, transfer, mobile money, wallet) are charged right after
checkout and may fail first. Cash is collected by the rider at the door.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from .catalog import PAYMENT_FAILURE_REASONS, PAYMENT_PROVIDERS
from .distributions import money, stable_seed, weighted_choice
from .models import Payment

P_RETRY_AFTER_FAILURE = 0.06


@dataclass(frozen=True, slots=True)
class PaymentAttempt:
    method: str
    provider: str | None
    status: str  # pending | successful | failed | refunded | partially_refunded
    created_at: datetime
    paid_at: datetime | None = None
    failure_reason: str | None = None
    refunded_amount: Decimal = Decimal("0.00")
    refunded_at: datetime | None = None
    status_at: datetime | None = None  # a status change with no timestamp column of its own


def provider_for(rng: random.Random, method: str) -> str | None:
    options = PAYMENT_PROVIDERS.get(method)
    return rng.choice(options) if options else None


def prepaid_attempts(
    rng: random.Random, method: str, ordered_at: datetime, *, all_fail: bool
) -> list[PaymentAttempt]:
    """Attempts for a prepaid order: optional failures, then (unless all_fail) a success."""
    provider = provider_for(rng, method)
    attempts: list[PaymentAttempt] = []
    at = ordered_at + timedelta(seconds=rng.randint(5, 40))
    failures = rng.randint(1, 3) if all_fail else (1 if rng.random() < P_RETRY_AFTER_FAILURE else 0)
    for _ in range(failures):
        attempts.append(
            PaymentAttempt(
                method=method,
                provider=provider,
                status="failed",
                created_at=at,
                failure_reason=weighted_choice(rng, PAYMENT_FAILURE_REASONS),
            )
        )
        at += timedelta(seconds=rng.randint(30, 150))
    if not all_fail:
        attempts.append(
            PaymentAttempt(
                method=method, provider=provider, status="successful", created_at=at, paid_at=at
            )
        )
    return attempts


def with_refund(
    attempt: PaymentAttempt, amount: Decimal, refunded_at: datetime, partial_share: float | None
) -> PaymentAttempt:
    """The captured attempt, refunded in full (partial_share None) or in part."""
    if partial_share is None:
        refunded, status = amount, "refunded"
    else:
        refunded = money(amount * Decimal(str(partial_share)))
        if not Decimal(0) < refunded < amount:  # tiny baskets: fall back to a full refund
            refunded, status = amount, "refunded"
        else:
            status = "partially_refunded"
    return PaymentAttempt(
        method=attempt.method,
        provider=attempt.provider,
        status=status,
        created_at=attempt.created_at,
        paid_at=attempt.paid_at,
        refunded_amount=refunded,
        refunded_at=refunded_at,
    )


def build_payments(
    order_id: int,
    amount: Decimal,
    currency: str,
    attempts: list[PaymentAttempt],
    ids: range | list[int],
    seed: int,
) -> list[Payment]:
    """Payment rows. transaction_ref is derived from the payment id, so every
    version of a row (pending, paid, refunded) carries the same reference."""
    payments = []
    for number, (payment_id, attempt) in enumerate(zip(ids, attempts, strict=True), start=1):
        updated_at = max(
            t
            for t in (attempt.created_at, attempt.paid_at, attempt.refunded_at, attempt.status_at)
            if t is not None
        )
        payments.append(
            Payment(
                payment_id=payment_id,
                order_id=order_id,
                payment_attempt_number=number,
                payment_method=attempt.method,
                payment_provider=attempt.provider,
                payment_status=attempt.status,
                amount=amount,
                refunded_amount=money(attempt.refunded_amount),
                currency=currency,
                transaction_ref=(
                    f"TX-{payment_id:010d}-{stable_seed(seed, 'tx', payment_id) % 16**6:06X}"
                    if attempt.method != "cash"
                    else None
                ),
                failure_reason=attempt.failure_reason,
                paid_at=attempt.paid_at,
                refunded_at=attempt.refunded_at,
                created_at=attempt.created_at,
                updated_at=updated_at,
            )
        )
    return payments
