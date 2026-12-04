"""Generate orders, and with them their items, payments, delivery and reviews.

One call produces one time batch (``config.batch_bounds(batch_no)``). For each
order the generator plans the whole story first, then turns it into rows:

    demand   when (lunch/dinner peaks, weekends), who (heavy-tailed customer
             activity), from where (a saved address), from which restaurant
             (same city, nearby zone preferred, popular ones more often)
    basket   1-4 dishes from that restaurant's menu
    pricing  subtotal, delivery fee from the zone's fee config and the route
             distance, service charge, VAT, promo, commission (every config
             snapshot is the one effective at ordered_at)
    outcome  delivered / refunded / cancelled (by customer, restaurant, system,
             rider or support), each with a consistent timeline across the
             order, its payment attempts and its delivery
    as of    the source is extracted at ``simulation_end``: orders still in
             flight then are pending / preparing / out_for_delivery, with no
             future timestamps anywhere

Pricing formulas (validated by validation.py and the database):
    service_charge = round(subtotal * service_charge_rate)
    vat_amount     = round((subtotal - discount + delivery_fee + service_charge) * tax_rate)
    total_amount   = subtotal + delivery_fee + service_charge + vat_amount - discount_amount
    vendor_commission_amount = round((subtotal - item discounts) * commission_rate)
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from .catalog import PAYMENT_METHOD_WEIGHTS, PRICE_SCALES, PROMO_CODES
from .config import GenerationConfig
from .customer_addresses import addresses_by_customer, usable_addresses
from .deliveries import FAILURE_REASONS, VEHICLE_SPEED_KMH, DeliveryPlan, build_delivery
from .distributions import (
    ORDER_HOUR_WEIGHTS,
    TimedPool,
    activity_weight,
    growth_weights,
    make_rng,
    money,
    pick_weighted_day,
    round_to_step,
    split_total,
    weighted_choice,
)
from .geography import World, route_km
from .models import (
    Customer,
    CustomerAddress,
    Delivery,
    MenuItem,
    Neighborhood,
    Order,
    OrderItem,
    Payment,
    Restaurant,
    Review,
    Rider,
)
from .order_items import BasketLine, Menu, build_order_items, choose_basket
from .payments import PaymentAttempt, build_payments, prepaid_attempts, provider_for, with_refund
from .reviews import (
    P_RESTAURANT_REVIEW,
    P_RESTAURANT_REVIEW_REFUNDED,
    P_RIDER_REVIEW,
    QualityBook,
    ReviewPlan,
    build_reviews,
    rating,
    text_for,
)
from .riders import ASSIGNABLE_STATUSES
from .state import GenerationState

ENTITY = "orders"

OUTCOME_WEIGHTS = (
    ("delivered", 0.885),
    ("refunded", 0.018),
    ("customer_cancelled", 0.045),
    ("restaurant_rejected", 0.025),
    ("payment_failed", 0.012),
    ("delivery_failed", 0.010),
    ("support_cancelled", 0.005),
)
CANCEL_REASONS = {
    "customer": ("changed_mind", "ordered_by_mistake", "taking_too_long", "wrong_delivery_address"),
    "restaurant": ("item_unavailable", "restaurant_too_busy", "restaurant_closing"),
    "support": ("duplicate_order", "suspected_fraud", "customer_request"),
}
CUSTOMER_NOTES = (
    "Please call when you arrive",
    "Leave at the gate",
    "Extra napkins please",
    "Ring the bell twice",
    "Deliver to the security post",
    "Please don't call, send a text",
)
P_SCHEDULED = 0.04
P_PROMO = 0.12
P_DEFAULT_ADDRESS = 0.8
P_SAME_ZONE_RESTAURANT = 0.55
PROMO_CAP_NGN = 3000
MAX_DELIVERY_KM = Decimal(10)  # restaurants further away are not shown to the customer

# A new account / restaurant / rider can transact shortly after it appears.
CUSTOMER_READY_AFTER = timedelta(hours=1)
RESTAURANT_READY_AFTER = timedelta(hours=2)
RIDER_READY_AFTER = timedelta(hours=1)

CUSTOMER_STATUS_ACTIVITY = {"active": 1.0, "inactive": 0.25, "suspended": 0.1}
RESTAURANT_STATUS_POPULARITY = {"active": 1.0, "inactive": 0.3, "suspended": 0.15}

MAX_SAMPLING_ATTEMPTS = 30


# =============================================================================
# The marketplace: who can trade with whom, and when
# =============================================================================


class Marketplace:
    """Time-aware pools over the generated population."""

    def __init__(
        self,
        config: GenerationConfig,
        customers: Sequence[Customer],
        addresses: Sequence[CustomerAddress],
        restaurants: Sequence[Restaurant],
        menu_items: Sequence[MenuItem],
        riders: Sequence[Rider],
    ) -> None:
        rng = make_rng(config.seed, "marketplace")
        self.customers = TimedPool(
            [
                (
                    c.signup_at + CUSTOMER_READY_AFTER,
                    activity_weight(rng) * CUSTOMER_STATUS_ACTIVITY[c.customer_status],
                    c,
                )
                for c in customers
            ]
        )
        self.addresses = addresses_by_customer(addresses)

        by_city: dict[int, list] = defaultdict(list)
        by_zone: dict[int, list] = defaultdict(list)
        for r in restaurants:
            entry = (
                r.created_at + RESTAURANT_READY_AFTER,
                rng.lognormvariate(0, 0.8) * RESTAURANT_STATUS_POPULARITY[r.restaurant_status],
                r,
            )
            by_city[r.city_id].append(entry)
            if r.delivery_zone_id is not None:
                by_zone[r.delivery_zone_id].append(entry)
        self.restaurants_by_city = {k: TimedPool(v) for k, v in by_city.items()}
        self.restaurants_by_zone = {k: TimedPool(v) for k, v in by_zone.items()}

        items: dict[int, list[MenuItem]] = defaultdict(list)
        for item in menu_items:
            items[item.restaurant_id].append(item)
        self.menus = {r.restaurant_id: Menu(items[r.restaurant_id], rng) for r in restaurants}

        riders_by_city: dict[int, list] = defaultdict(list)
        for rider in riders:
            if rider.rider_status in ASSIGNABLE_STATUSES:
                riders_by_city[rider.city_id].append(
                    (rider.joined_at + RIDER_READY_AFTER, rng.uniform(0.5, 1.5), rider)
                )
        self.riders_by_city = {k: TimedPool(v) for k, v in riders_by_city.items()}


def orders_per_batch(config: GenerationConfig) -> list[int]:
    """Order volume per time batch, rising with ``config.growth``; sums to volumes.orders."""
    return split_total(config.volumes.orders, growth_weights(config.batch_count, config.growth))


# =============================================================================
# Planning one order
# =============================================================================


@dataclass(slots=True)
class OrderPlan:
    ordered_at: datetime
    customer: Customer
    address: CustomerAddress
    neighborhood: Neighborhood
    restaurant: Restaurant
    lines: list[BasketLine]
    channel: str | None = None
    note: str | None = None
    scheduled_for: datetime | None = None
    promo_code: str | None = None
    subtotal: Decimal = Decimal(0)
    delivery_fee: Decimal = Decimal(0)
    service_charge: Decimal = Decimal(0)
    vat_amount: Decimal = Decimal(0)
    discount_amount: Decimal = Decimal(0)
    total_amount: Decimal = Decimal(0)
    commission_amount: Decimal = Decimal(0)
    distance_km: Decimal | None = None
    status: str = "pending"
    accepted_at: datetime | None = None
    ready_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancelled_by: str | None = None
    cancellation_reason: str | None = None
    updated_at: datetime | None = None
    attempts: list[PaymentAttempt] = field(default_factory=list)
    delivery: DeliveryPlan | None = None
    reviews: list[ReviewPlan] = field(default_factory=list)


def _minutes(rng: random.Random, low: float, high: float) -> timedelta:
    return timedelta(minutes=rng.uniform(low, high))


def _order_time(
    rng: random.Random, config: GenerationConfig, start: datetime, end: datetime
) -> datetime:
    day = pick_weighted_day(rng, start, max(1, (end - start).days))
    local_hour = rng.choices(range(24), weights=ORDER_HOUR_WEIGHTS, k=1)[0]
    # Local time is ~UTC+1 in the main markets; keep the result inside the window.
    at = day + timedelta(hours=local_hour - 1, seconds=rng.randrange(3600))
    latest = min(end, config.simulation_end) - timedelta(seconds=1)
    return min(max(at, start), latest)


def _pick_participants(
    rng: random.Random, world: World, market: Marketplace, at: datetime
) -> tuple[Customer, CustomerAddress, Neighborhood, Restaurant] | None:
    customer = market.customers.pick(rng, at)
    if customer is None:
        return None
    addresses = usable_addresses(market.addresses.get(customer.customer_id, ()), at)
    if not addresses:
        return None
    if len(addresses) == 1 or rng.random() < P_DEFAULT_ADDRESS:
        address = addresses[0]
    else:
        address = rng.choice(addresses[1:])
    neighborhood = world.neighborhood_by_id[address.neighborhood_id]

    restaurant = None
    zone_pool = market.restaurants_by_zone.get(neighborhood.delivery_zone_id)
    if zone_pool is not None and rng.random() < P_SAME_ZONE_RESTAURANT:
        restaurant = zone_pool.pick(rng, at)
    if restaurant is None:
        # Elsewhere in the city, but within the delivery radius (a few tries).
        city_pool = market.restaurants_by_city.get(address.city_id)
        for _ in range(4 if city_pool else 0):
            candidate = city_pool.pick(rng, at)
            if candidate is None:
                break
            km = route_km(
                candidate.latitude, candidate.longitude, address.latitude, address.longitude
            )
            if km is None or km <= MAX_DELIVERY_KM:
                restaurant = candidate
                break
        if restaurant is None and zone_pool is not None:
            restaurant = zone_pool.pick(rng, at)
    if restaurant is None or not market.menus[restaurant.restaurant_id].items:
        return None

    riders = market.riders_by_city.get(address.city_id)
    if riders is None or riders.eligible_count(at) == 0:
        return None
    return customer, address, neighborhood, restaurant


def _price(rng: random.Random, world: World, plan: OrderPlan) -> None:
    country = plan.restaurant.country_code
    scale = PRICE_SCALES[country]
    plan.subtotal = sum((line.subtotal for line in plan.lines), Decimal(0))
    item_discounts = sum((line.discount for line in plan.lines), Decimal(0))

    promo = Decimal(0)
    if rng.random() < P_PROMO:
        plan.promo_code, share = rng.choice(PROMO_CODES)
        cap = round_to_step(PROMO_CAP_NGN * scale.factor, scale.step)
        promo = min(money((plan.subtotal - item_discounts) * share), cap)
    plan.discount_amount = item_discounts + promo

    fee_config = world.fee_config_by_zone[plan.neighborhood.delivery_zone_id]
    plan.distance_km = route_km(
        plan.restaurant.latitude,
        plan.restaurant.longitude,
        plan.address.latitude,
        plan.address.longitude,
    )
    fee = fee_config.base_fee + fee_config.per_km_fee * (plan.distance_km or Decimal(0))
    if fee_config.minimum_fee is not None:
        fee = max(fee, fee_config.minimum_fee)
    if fee_config.maximum_fee is not None:
        fee = min(fee, fee_config.maximum_fee)
    plan.delivery_fee = round_to_step(float(fee), scale.step)

    service = world.service_charge_by_country[country]
    plan.service_charge = money(plan.subtotal * service.percentage_rate)

    tax = world.tax_by_country[country]
    taxable = plan.subtotal - plan.discount_amount + plan.delivery_fee + plan.service_charge
    plan.vat_amount = money(taxable * tax.tax_rate)

    plan.total_amount = (
        plan.subtotal
        + plan.delivery_fee
        + plan.service_charge
        + plan.vat_amount
        - plan.discount_amount
    )
    commission = world.commission_by_country_tier[(country, plan.restaurant.restaurant_tier)]
    plan.commission_amount = money((plan.subtotal - item_discounts) * commission.commission_rate)


def _keep(ts: datetime | None, limit: datetime | None) -> datetime | None:
    """ts if it happened by ``limit`` (None limit = no limit)."""
    if ts is None:
        return None
    return ts if limit is None or ts <= limit else None


def _plan_lifecycle(
    rng: random.Random,
    market: Marketplace,
    quality: QualityBook,
    plan: OrderPlan,
    as_of: datetime,
) -> None:
    restaurant = plan.restaurant
    t0 = plan.ordered_at
    outcome = weighted_choice(rng, OUTCOME_WEIGHTS)
    method = weighted_choice(rng, PAYMENT_METHOD_WEIGHTS[restaurant.country_code])
    prepaid = method != "cash"
    if outcome == "payment_failed" and not prepaid:
        outcome = "delivered"

    # ---- payment attempts (prepaid are charged at checkout) -----------------
    if prepaid:
        attempts = prepaid_attempts(rng, method, t0, all_fail=outcome == "payment_failed")
    else:
        attempts = [PaymentAttempt(method="cash", provider=None, status="pending", created_at=t0)]
    checkout_done = attempts[-1].created_at

    # ---- the full planned timeline ---------------------------------------------
    accepted = (
        None
        if outcome in {"payment_failed", "restaurant_rejected"}
        else (checkout_done + _minutes(rng, 0.7, 6))
    )
    if outcome == "customer_cancelled" and rng.random() < 0.7:
        accepted = None  # cancelled before the restaurant accepted

    ready = assigned = arrived = pickup = delivered = estimated = None
    rider: Rider | None = None
    if accepted is not None:
        prep = max(5.0, rng.gauss(restaurant.avg_prep_time_minutes or 20, 6))
        ready = accepted + timedelta(minutes=prep)
        if plan.scheduled_for is not None:
            ready = max(ready, plan.scheduled_for - timedelta(minutes=20))
        to_restaurant = _minutes(rng, 3, 14)
        assigned = max(
            accepted + _minutes(rng, 0.5, 3), ready - to_restaurant - _minutes(rng, 0, 5)
        )
        rider = market.riders_by_city[plan.address.city_id].pick(rng, assigned)
        arrived = assigned + to_restaurant
        pickup = max(arrived, ready) + _minutes(rng, 1, 4)
        km = float(plan.distance_km or 1)
        ride = timedelta(hours=km / VEHICLE_SPEED_KMH[rider.vehicle_type]) + _minutes(rng, 2, 8)
        delivered = pickup + ride
        promise_base = plan.scheduled_for or (
            accepted + timedelta(minutes=restaurant.avg_prep_time_minutes or 20)
        )
        estimated = promise_base + timedelta(hours=km / 20) + timedelta(minutes=12)

    cancelled_by = reason = failure_reason = None
    final_at = delivered
    if outcome == "customer_cancelled":
        cancelled_by, reason = "customer", rng.choice(CANCEL_REASONS["customer"])
        final_at = (
            (accepted + _minutes(rng, 1, 10))
            if accepted
            else (checkout_done + _minutes(rng, 0.5, 5))
        )
    elif outcome == "restaurant_rejected":
        cancelled_by, reason = "restaurant", rng.choice(CANCEL_REASONS["restaurant"])
        final_at = checkout_done + _minutes(rng, 2, 15)
    elif outcome == "payment_failed":
        cancelled_by, reason = "system", "payment_failed"
        final_at = checkout_done + _minutes(rng, 10, 15)
    elif outcome == "support_cancelled":
        cancelled_by, reason = "support", rng.choice(CANCEL_REASONS["support"])
        final_at = accepted + _minutes(rng, 2, 25)
    elif outcome == "delivery_failed":
        cancelled_by, reason = "rider", "delivery_failed"
        failure_reason = weighted_choice(rng, FAILURE_REASONS)
        final_at = pickup + _minutes(rng, 15, 45)

    cancelled = cancelled_by is not None
    if cancelled:  # nothing after the cancellation happened
        cut = final_at
        ready, assigned, arrived, pickup = (
            _keep(t, cut) for t in (ready, assigned, arrived, pickup)
        )
        delivered = None

    # ---- what is visible at extract time (as_of) -------------------------------
    finished = final_at <= as_of
    limit = None if finished else as_of
    accepted, ready, assigned, arrived, pickup = (
        _keep(t, limit) for t in (accepted, ready, assigned, arrived, pickup)
    )
    if not finished:
        delivered = None
    attempts = [a for a in attempts if a.created_at <= as_of] or [
        PaymentAttempt(
            method=method, provider=provider_for(rng, method), status="pending", created_at=t0
        )
    ]

    refund_at = None
    if finished and cancelled:
        plan.status = "cancelled"
        plan.cancelled_at = final_at
        plan.cancelled_by, plan.cancellation_reason = cancelled_by, reason
        captured = attempts[-1]
        if captured.status == "successful":  # prepaid: money goes back
            when = final_at + _minutes(rng, 5, 90)
            if when <= as_of:
                attempts[-1] = with_refund(captured, plan.total_amount, when, None)
                refund_at = when
        elif captured.method == "cash":
            attempts[-1] = PaymentAttempt(
                method="cash",
                provider=None,
                status="failed",
                created_at=captured.created_at,
                failure_reason="order_cancelled",
            )
    elif finished:
        plan.status = "delivered"
        plan.completed_at = delivered
        if attempts[-1].method == "cash":
            attempts[-1] = PaymentAttempt(
                method="cash",
                provider=None,
                status="successful",
                created_at=attempts[-1].created_at,
                paid_at=delivered,
            )
        if outcome == "refunded":
            when = delivered + _minutes(rng, 20, 36 * 60)
            if when <= as_of:
                share = rng.uniform(0.1, 0.5) if rng.random() < 0.45 else None
                attempts[-1] = with_refund(attempts[-1], plan.total_amount, when, share)
                plan.status = "refunded"
                refund_at = when
    else:  # still in flight at extract time
        if accepted is None:
            plan.status = "pending"
        elif ready is None:
            early = as_of < accepted + timedelta(minutes=2) or (
                plan.scheduled_for is not None
                and as_of < plan.scheduled_for - timedelta(minutes=60)
            )
            plan.status = "accepted" if early else "preparing"
        elif pickup is None:
            plan.status = "ready_for_pickup"
        else:
            plan.status = "out_for_delivery"

    plan.accepted_at, plan.ready_at = accepted, ready
    plan.attempts = attempts

    # ---- delivery row (exists once the restaurant accepted) ---------------------
    if accepted is not None:
        if plan.status in {"delivered", "refunded"}:
            d_status = "delivered"
        elif outcome == "delivery_failed" and finished:
            d_status = "failed"
        elif plan.status == "cancelled":
            d_status = "cancelled"
        elif assigned is None:
            d_status = "pending_assignment"
        elif pickup is None:
            d_status = "assigned"
        else:
            d_status = "picked_up" if as_of < pickup + timedelta(minutes=3) else "in_transit"
        plan.delivery = DeliveryPlan(
            rider_id=rider.rider_id if (rider is not None and assigned is not None) else None,
            status=d_status,
            distance_km=plan.distance_km,
            created_at=accepted,
            assigned_at=assigned,
            arrived_at_pickup_at=arrived,
            pickup_at=pickup,
            delivered_at=delivered if d_status == "delivered" else None,
            estimated_delivery_at=estimated,
            failure_reason=failure_reason if d_status == "failed" else None,
        )

    # ---- reviews ----------------------------------------------------------------------
    if plan.status in {"delivered", "refunded"} and delivered is not None:
        late = estimated is not None and delivered > estimated + timedelta(minutes=10)
        penalty = (1.0 if late else 0.0) + (1.5 if plan.status == "refunded" else 0.0)
        p_restaurant = (
            P_RESTAURANT_REVIEW_REFUNDED if plan.status == "refunded" else P_RESTAURANT_REVIEW
        )
        targets = []
        if rng.random() < p_restaurant:
            targets.append(("restaurant", restaurant.restaurant_id))
        if rider is not None and rng.random() < P_RIDER_REVIEW:
            targets.append(("rider", rider.rider_id))
        for kind, target_id in targets:
            review_at = delivered + timedelta(minutes=10 + min(2870.0, rng.expovariate(1 / 240)))
            if review_at > as_of:
                continue
            stars = rating(
                rng,
                quality.quality(kind, target_id),
                penalty if kind == "restaurant" else (1.0 if late else 0.0),
            )
            plan.reviews.append(
                ReviewPlan(kind, target_id, stars, text_for(rng, kind, stars), review_at)
            )

    plan.updated_at = max(
        t
        for t in (
            t0,
            plan.accepted_at,
            plan.ready_at,
            plan.completed_at,
            plan.cancelled_at,
            refund_at,
        )
        if t is not None
    )


# =============================================================================
# One batch
# =============================================================================


@dataclass(slots=True)
class OrderBatch:
    batch_no: int
    orders: list[Order] = field(default_factory=list)
    order_items: list[OrderItem] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)
    deliveries: list[Delivery] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)

    def records(self) -> list:
        return [*self.orders, *self.order_items, *self.payments, *self.deliveries, *self.reviews]


def batch_id(batch_no: int) -> str:
    return f"b{batch_no:04d}"


def generate_order_batch(
    config: GenerationConfig,
    world: World,
    market: Marketplace,
    state: GenerationState,
    quality: QualityBook,
    batch_no: int,
    order_count: int,
) -> OrderBatch:
    rng = make_rng(config.seed, ENTITY, batch_no)
    start, end = config.batch_bounds(batch_no)
    as_of = config.simulation_end
    settings = config.customers

    plans: list[OrderPlan] = []
    for _ in range(order_count):
        for _attempt in range(MAX_SAMPLING_ATTEMPTS):
            at = _order_time(rng, config, start, end)
            picked = _pick_participants(rng, world, market, at)
            if picked is not None:
                break
        else:
            continue  # nobody could trade at any sampled time (only in tiny configs)

        customer, address, neighborhood, restaurant = picked
        plan = OrderPlan(
            ordered_at=at,
            customer=customer,
            address=address,
            neighborhood=neighborhood,
            restaurant=restaurant,
            lines=choose_basket(rng, market.menus[restaurant.restaurant_id]),
        )
        roll = rng.random()
        if roll < 0.02:
            plan.channel = None
        elif customer.signup_channel is not None and roll < 0.8:
            plan.channel = customer.signup_channel
        else:
            plan.channel = weighted_choice(rng, settings.channel_weights)
        plan.note = rng.choice(CUSTOMER_NOTES) if rng.random() < 0.1 else None
        if rng.random() < P_SCHEDULED:
            ahead = at + timedelta(hours=rng.uniform(1, 20))
            plan.scheduled_for = ahead.replace(
                minute=(ahead.minute // 15) * 15, second=0, microsecond=0
            ) + timedelta(minutes=15)
        _price(rng, world, plan)
        _plan_lifecycle(rng, market, quality, plan, as_of)
        plans.append(plan)

    plans.sort(key=lambda p: (p.ordered_at, p.customer.customer_id))
    return _build_batch(config, world, state, batch_no, plans, rng)


def _allocate(state: GenerationState, entity: str, count: int, batch_no: int) -> list[int]:
    return list(state.allocate_ids(entity, count, batch_id(batch_no))) if count else []


def _build_batch(
    config: GenerationConfig,
    world: World,
    state: GenerationState,
    batch_no: int,
    plans: list[OrderPlan],
    rng: random.Random,
) -> OrderBatch:
    batch = OrderBatch(batch_no)
    if not plans:
        return batch

    order_ids = iter(_allocate(state, "orders", len(plans), batch_no))
    item_ids = iter(_allocate(state, "order_items", sum(len(p.lines) for p in plans), batch_no))
    payment_ids = iter(_allocate(state, "payments", sum(len(p.attempts) for p in plans), batch_no))
    delivery_ids = iter(
        _allocate(state, "deliveries", sum(p.delivery is not None for p in plans), batch_no)
    )
    review_ids = iter(_allocate(state, "reviews", sum(len(p.reviews) for p in plans), batch_no))

    for plan in plans:
        order_id = next(order_ids)
        r = plan.restaurant
        country = r.country_code
        city = world.city_by_id[plan.address.city_id]
        tax = world.tax_by_country[country]
        service = world.service_charge_by_country[country]
        commission = world.commission_by_country_tier[(country, r.restaurant_tier)]
        fee = world.fee_config_by_zone[plan.neighborhood.delivery_zone_id]

        batch.orders.append(
            Order(
                order_id=order_id,
                order_reference=f"CHD-{plan.ordered_at:%y%m%d}-{order_id:08d}",
                customer_id=plan.customer.customer_id,
                restaurant_id=r.restaurant_id,
                order_status=plan.status,
                order_channel=plan.channel,
                scheduled_for=plan.scheduled_for,
                is_scheduled=plan.scheduled_for is not None,
                subtotal=plan.subtotal,
                delivery_fee=plan.delivery_fee,
                service_charge_config_id=service.service_charge_config_id,
                service_charge_rate=service.percentage_rate,
                service_charge=plan.service_charge,
                tax_config_id=tax.tax_config_id,
                tax_rate=tax.tax_rate,
                vat_amount=plan.vat_amount,
                discount_amount=plan.discount_amount,
                promo_code=plan.promo_code,
                total_amount=plan.total_amount,
                restaurant_commission_config_id=commission.restaurant_commission_config_id,
                commission_rate=commission.commission_rate,
                vendor_commission_amount=plan.commission_amount,
                currency=city.country.default_currency,
                country_code=country,
                delivery_fee_config_id=fee.delivery_fee_config_id,
                delivery_address_id=plan.address.customer_address_id,
                delivery_address=plan.address.address_line,
                delivery_city_id=plan.address.city_id,
                delivery_neighborhood_id=plan.address.neighborhood_id,
                delivery_zone_id=plan.neighborhood.delivery_zone_id,
                delivery_city=city.city.city_name,
                delivery_state=city.city.state_region,
                delivery_latitude=plan.address.latitude,
                delivery_longitude=plan.address.longitude,
                customer_note=plan.note,
                ordered_at=plan.ordered_at,
                accepted_at=plan.accepted_at,
                ready_at=plan.ready_at,
                completed_at=plan.completed_at,
                cancelled_at=plan.cancelled_at,
                cancelled_by=plan.cancelled_by,
                cancellation_reason=plan.cancellation_reason,
                created_at=plan.ordered_at,
                updated_at=plan.updated_at,
            )
        )
        batch.order_items.extend(
            build_order_items(
                order_id, plan.lines, [next(item_ids) for _ in plan.lines], plan.ordered_at
            )
        )
        batch.payments.extend(
            build_payments(
                order_id,
                plan.total_amount,
                city.country.default_currency,
                plan.attempts,
                [next(payment_ids) for _ in plan.attempts],
                rng,
            )
        )
        if plan.delivery is not None:
            batch.deliveries.append(build_delivery(next(delivery_ids), order_id, plan.delivery))
        batch.reviews.extend(
            build_reviews(
                order_id,
                plan.customer.customer_id,
                plan.reviews,
                [next(review_ids) for _ in plan.reviews],
            )
        )
    return batch
