"""Changes to rows written in an earlier week (stored in sim.changes).

A week's own rows are written as they look at the END of that week. Whatever
happens to them later (order completes, refund, review written days later...) becomes a
SourceChange, applied in the week it happens (``apply_batch``).

No hard deletes: without CDC an updated_at extract cannot see them, so
they are out of scope until CDC is added.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal

ORDER_LIFECYCLE = "order_lifecycle"  # rows change in a later week (complete, refund, review)
LATE_ARRIVAL = "late_arrival"  # an order synced 1-2 weeks late, with its old event times
DUPLICATE_ORDER = "duplicate_order"  # a twin order seconds after the first (double tap)
BACKFILL = "backfill"  # finance re-rates commission on a past window, in one UPDATE


@dataclass(frozen=True, slots=True)
class SourceChange:
    problem: str
    op: str  # upsert
    origin_batch: int
    apply_batch: int
    effective_at: datetime
    record: object  # the full row after the change


def _json_default(value: object) -> str:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Cannot serialise {type(value).__name__}")


def payload(record: object) -> str:
    """The row as JSON, read back by jsonb_populate_record in the writer."""
    return json.dumps(asdict(record), default=_json_default)
