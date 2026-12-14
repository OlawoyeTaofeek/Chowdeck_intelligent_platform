"""Delivery rows (one per accepted order).

Rules (CHECKs chk_deliveries_*, validation.py):
    * assigned / picked_up / in_transit / delivered need a rider and assigned_at;
      picked_up and later need pickup_at; delivered <=> delivered_at;
      failure_reason only when failed;
    * assigned_at <= arrived_at_pickup_at <= pickup_at <= delivered_at;
    * the rider works in the restaurant's market.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .models import Delivery

# Average door-to-door speed in city traffic, km/h.
VEHICLE_SPEED_KMH = {"motorcycle": 22.0, "car": 17.0, "van": 15.0, "bicycle": 12.0, "on_foot": 5.0}
FAILURE_REASONS = (
    ("customer_unreachable", 0.45),
    ("wrong_address", 0.20),
    ("customer_refused", 0.10),
    ("rider_vehicle_breakdown", 0.15),
    ("unsafe_location", 0.10),
)


@dataclass(frozen=True, slots=True)
class DeliveryPlan:
    rider_id: int | None
    status: str
    distance_km: Decimal | None
    created_at: datetime
    assigned_at: datetime | None
    arrived_at_pickup_at: datetime | None
    pickup_at: datetime | None
    delivered_at: datetime | None
    estimated_delivery_at: datetime | None
    failure_reason: str | None
    status_at: datetime | None = None  # when the current status began


def build_delivery(delivery_id: int, order_id: int, plan: DeliveryPlan) -> Delivery:
    updated_at = max(
        t
        for t in (
            plan.created_at,
            plan.assigned_at,
            plan.arrived_at_pickup_at,
            plan.pickup_at,
            plan.delivered_at,
            plan.status_at,
        )
        if t is not None
    )
    return Delivery(
        delivery_id=delivery_id,
        order_id=order_id,
        rider_id=plan.rider_id,
        delivery_status=plan.status,
        distance_km=plan.distance_km,
        arrived_at_pickup_at=plan.arrived_at_pickup_at,
        assigned_at=plan.assigned_at,
        pickup_at=plan.pickup_at,
        delivered_at=plan.delivered_at,
        estimated_delivery_at=plan.estimated_delivery_at,
        failure_reason=plan.failure_reason,
        created_at=plan.created_at,
        updated_at=updated_at,
    )
