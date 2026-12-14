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
    as of    each order's story is drawn once (OrderStory), then shown as the
             database sees it at the END of its batch: orders still in flight
             are pending / preparing / out_for_delivery. Each later batch in
             which its rows look different gets a SourceChange (changes.py),
             applied in that batch with the real updated_at. No future
             timestamps anywhere.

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
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal

from .catalog import PAYMENT_METHOD_WEIGHTS, PRICE_SCALES, PROMO_CODES
from .changes import BACKFILL, DUPLICATE_ORDER, LATE_ARRIVAL, ORDER_LIFECYCLE, SourceChange
from .config import GenerationConfig
from .customer_addresses import addresses_by_customer, usable_addresses
from .deliveries import FAILURE_REASONS, VEHICLE_SPEED_KMH, DeliveryPlan, build_delivery
from .distributions import (
    ORDER_HOUR_WEIGHTS,
    TimedPool,
    activity_weight,
    make_rng,
    money,
    pick_weighted_day,
    round_to_step,
    split_total,
    stable_seed,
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
from .payments import PaymentAttempt, build_payments, prepaid_attempts, with_refund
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
P_TIP = 0.3  # after the app release that adds tipping
TIPS_NGN = (100, 200, 200, 300, 500, 500, 1000)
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
    """Order volume per time batch; sums to volumes.orders.

    Orders follow the size of the customer base, not the signup rate: signups have density
    1 + growth * x over the run (x in [0, 1]), so the base at x is x + growth * x**2 / 2.
    Launch week therefore has a few dozen orders, and orders per customer stay plausible
    (a separate ramp gave ~7 orders per customer per week in the first weeks).
    """
    n, g = config.batch_count, config.growth
    weights = [x + g * x * x / 2 for x in ((i + 0.5) / n for i in range(n))]
    return split_total(config.volumes.orders, weights)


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
    review_index: list[int] = field(default_factory=list)  # visible story.reviews
    rider_tip: Decimal | None = None
    is_duplicate: bool = False  # the second order of a double tap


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


@dataclass(slots=True)
class OrderStory:
    """Everything that will ever happen to one order, whenever we look."""

    outcome: str
    attempts: list[PaymentAttempt]
    accepted: datetime | None
    ready: datetime | None
    assigned: datetime | None
    arrived: datetime | None
    pickup: datetime | None
    delivered: datetime | None
    estimated: datetime | None
    rider: Rider | None
    final_at: datetime
    cancelled_by: str | None
    reason: str | None
    failure_reason: str | None
    refund_at: datetime | None
    refund_share: float | None
    reviews: list[ReviewPlan]

    @property
    def cancelled(self) -> bool:
        return self.cancelled_by is not None

    @property
    def last_event_at(self) -> datetime:
        times = (self.final_at, self.refund_at, *(r.review_at for r in self.reviews))
        return max(t for t in times if t is not None)


def _plan_story(
    rng: random.Random, market: Marketplace, quality: QualityBook, plan: OrderPlan
) -> OrderStory:
    """Draw the order's whole story once; _apply_cutoff decides what is visible when."""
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

    # ---- refund -------------------------------------------------------------------
    refund_at = share = None
    if cancelled and attempts[-1].status == "successful":  # prepaid: money goes back
        refund_at = final_at + _minutes(rng, 5, 90)
    elif not cancelled and outcome == "refunded":
        refund_at = delivered + _minutes(rng, 20, 36 * 60)
        share = rng.uniform(0.1, 0.5) if rng.random() < 0.45 else None

    # ---- reviews (after delivery, up to two days later) -------------------------------
    reviews: list[ReviewPlan] = []
    if not cancelled:
        late = estimated is not None and delivered > estimated + timedelta(minutes=10)
        refunded = outcome == "refunded"
        penalty = (1.0 if late else 0.0) + (1.5 if refunded else 0.0)
        p_restaurant = P_RESTAURANT_REVIEW_REFUNDED if refunded else P_RESTAURANT_REVIEW
        targets = []
        if rng.random() < p_restaurant:
            targets.append(("restaurant", restaurant.restaurant_id))
        if rider is not None and rng.random() < P_RIDER_REVIEW:
            targets.append(("rider", rider.rider_id))
        for kind, target_id in targets:
            review_at = delivered + timedelta(minutes=10 + min(2870.0, rng.expovariate(1 / 240)))
            stars = rating(
                rng,
                quality.quality(kind, target_id),
                penalty if kind == "restaurant" else (1.0 if late else 0.0),
            )
            reviews.append(
                ReviewPlan(kind, target_id, stars, text_for(rng, kind, stars), review_at)
            )

    return OrderStory(
        outcome=outcome,
        attempts=attempts,
        accepted=accepted,
        ready=ready,
        assigned=assigned,
        arrived=arrived,
        pickup=pickup,
        delivered=delivered,
        estimated=estimated,
        rider=rider,
        final_at=final_at,
        cancelled_by=cancelled_by,
        reason=reason,
        failure_reason=failure_reason,
        refund_at=refund_at,
        refund_share=share,
        reviews=reviews,
    )


def _apply_cutoff(story: OrderStory, plan: OrderPlan, as_of: datetime) -> None:
    """Set the plan's visible state to what the database shows at ``as_of``.

    Pure (no random draws), so the snapshots of one order at different cut-offs
    are always consistent: a later one only adds what happened in between.
    """
    s = story
    t0 = plan.ordered_at
    finished = s.final_at <= as_of
    limit = None if finished else as_of
    accepted, ready, assigned, arrived, pickup = (
        _keep(t, limit) for t in (s.accepted, s.ready, s.assigned, s.arrived, s.pickup)
    )
    delivered = s.delivered if finished else None
    first = s.attempts[0]
    attempts = [a for a in s.attempts if a.created_at <= as_of] or [
        PaymentAttempt(
            method=first.method, provider=first.provider, status="pending", created_at=t0
        )
    ]
    refunded_by_now = s.refund_at is not None and s.refund_at <= as_of

    plan.completed_at = plan.cancelled_at = None
    plan.cancelled_by = plan.cancellation_reason = None
    status_at = t0  # when the current order status began
    refund_at = None
    if finished and s.cancelled:
        plan.status = "cancelled"
        plan.cancelled_at = s.final_at
        plan.cancelled_by, plan.cancellation_reason = s.cancelled_by, s.reason
        captured = attempts[-1]
        if captured.status == "successful":
            if refunded_by_now:
                attempts[-1] = with_refund(captured, plan.total_amount, s.refund_at, None)
                refund_at = s.refund_at
        elif captured.method == "cash":
            attempts[-1] = PaymentAttempt(
                method="cash",
                provider=None,
                status="failed",
                created_at=captured.created_at,
                failure_reason="order_cancelled",
                status_at=s.final_at,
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
        if refunded_by_now:
            attempts[-1] = with_refund(attempts[-1], plan.total_amount, s.refund_at, s.refund_share)
            plan.status = "refunded"
            refund_at = s.refund_at
    elif accepted is None:  # still in flight from here on
        plan.status = "pending"
    elif ready is None:
        preparing_from = accepted + timedelta(minutes=2)
        if plan.scheduled_for is not None:
            preparing_from = max(preparing_from, plan.scheduled_for - timedelta(minutes=60))
        if as_of < preparing_from:
            plan.status, status_at = "accepted", accepted
        else:
            plan.status, status_at = "preparing", preparing_from
    elif pickup is None:
        plan.status, status_at = "ready_for_pickup", ready
    else:
        plan.status, status_at = "out_for_delivery", pickup

    plan.accepted_at, plan.ready_at = accepted, ready
    plan.attempts = attempts
    plan.updated_at = max(
        t
        for t in (
            t0,
            accepted,
            ready,
            plan.completed_at,
            plan.cancelled_at,
            refund_at,
            status_at,
        )
        if t is not None
    )

    # ---- delivery row (exists once the restaurant accepted) ---------------------
    plan.delivery = None
    if accepted is not None:
        if plan.status in {"delivered", "refunded"}:
            d_status, since = "delivered", delivered
        elif s.outcome == "delivery_failed" and finished:
            d_status, since = "failed", s.final_at
        elif plan.status == "cancelled":
            d_status, since = "cancelled", s.final_at
        elif assigned is None:
            d_status, since = "pending_assignment", accepted
        elif pickup is None:
            d_status, since = "assigned", assigned
        elif as_of < pickup + timedelta(minutes=3):
            d_status, since = "picked_up", pickup
        else:
            d_status, since = "in_transit", pickup + timedelta(minutes=3)
        plan.delivery = DeliveryPlan(
            rider_id=s.rider.rider_id if (s.rider is not None and assigned is not None) else None,
            status=d_status,
            distance_km=plan.distance_km,
            created_at=accepted,
            assigned_at=assigned,
            arrived_at_pickup_at=arrived,
            pickup_at=pickup,
            delivered_at=delivered if d_status == "delivered" else None,
            estimated_delivery_at=s.estimated,
            failure_reason=s.failure_reason if d_status == "failed" else None,
            status_at=since,
        )

    # ---- reviews written by now (indexes into story.reviews keep their ids stable) ----
    done = plan.status in {"delivered", "refunded"}
    plan.review_index = [i for i, r in enumerate(s.reviews) if done and r.review_at <= as_of]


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
    changes: list[SourceChange] = field(default_factory=list)  # applied in later batches

    def records(self) -> list:
        return [*self.orders, *self.order_items, *self.payments, *self.deliveries, *self.reviews]

    def add(self, row: Order | Payment | Delivery | Review) -> None:
        {
            Order: self.orders,
            OrderItem: self.order_items,
            Payment: self.payments,
            Delivery: self.deliveries,
            Review: self.reviews,
        }[type(row)].append(row)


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
    settings = config.customers

    release = config.problems.schema_release_batch
    tips_from = config.batch_bounds(release)[0] if release else None
    latest = min(end, config.simulation_end) - timedelta(seconds=1)

    plans: list[tuple[OrderPlan, OrderStory]] = []
    for _ in range(order_count):
        if len(plans) >= order_count:  # duplicates count towards the week's orders
            break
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
        if tips_from is not None and at >= tips_from and rng.random() < P_TIP:
            scale = PRICE_SCALES[restaurant.country_code]
            plan.rider_tip = round_to_step(rng.choice(TIPS_NGN) * scale.factor, scale.step)
        plans.append((plan, _plan_story(rng, market, quality, plan)))

        if len(plans) < order_count and rng.random() < config.problems.duplicate_order_rate:
            seconds = timedelta(seconds=rng.uniform(5, 60))
            twin = replace(plan, ordered_at=min(at + seconds, latest), is_duplicate=True)
            plans.append((twin, _plan_story(rng, market, quality, twin)))

    plans.sort(key=lambda ps: (ps[0].ordered_at, ps[0].customer.customer_id))
    return _build_batch(config, world, state, batch_no, plans)


def _allocate(state: GenerationState, entity: str, count: int, batch_no: int) -> list[int]:
    return list(state.allocate_ids(entity, count, batch_id(batch_no))) if count else []


@dataclass(slots=True)
class _OrderIds:
    """IDs for every row the order will EVER have, reserved in its own batch."""

    order: int
    items: list[int]
    payments: list[int]  # one per planned attempt
    delivery: int | None
    reviews: list[int]  # one per planned review


def _build_batch(
    config: GenerationConfig,
    world: World,
    state: GenerationState,
    batch_no: int,
    plans: list[tuple[OrderPlan, OrderStory]],
) -> OrderBatch:
    batch = OrderBatch(batch_no)
    if not plans:
        return batch

    order_ids = iter(_allocate(state, "orders", len(plans), batch_no))
    item_ids = iter(_allocate(state, "order_items", sum(len(p.lines) for p, _ in plans), batch_no))
    payment_ids = iter(
        _allocate(state, "payments", sum(len(s.attempts) for _, s in plans), batch_no)
    )
    delivery_ids = iter(
        _allocate(state, "deliveries", sum(s.accepted is not None for _, s in plans), batch_no)
    )
    review_ids = iter(_allocate(state, "reviews", sum(len(s.reviews) for _, s in plans), batch_no))

    for plan, story in plans:
        ids = _OrderIds(
            order=next(order_ids),
            items=[next(item_ids) for _ in plan.lines],
            payments=[next(payment_ids) for _ in story.attempts],
            delivery=next(delivery_ids) if story.accepted is not None else None,
            reviews=[next(review_ids) for _ in story.reviews],
        )
        items = build_order_items(ids.order, plan.lines, ids.items, plan.ordered_at)
        _add_versions(config, world, batch, plan, story, ids, items)
    return batch


_PK = {
    Order: "order_id",
    OrderItem: "order_item_id",
    Payment: "payment_id",
    Delivery: "delivery_id",
    Review: "review_id",
}


def _key(row: object) -> tuple[str, int]:
    return type(row).__name__, getattr(row, _PK[type(row)])


def _add_versions(
    config: GenerationConfig,
    world: World,
    batch: OrderBatch,
    plan: OrderPlan,
    story: OrderStory,
    ids: _OrderIds,
    items: list[OrderItem],
) -> None:
    """Write the order's rows as of the end of its week, then plan every later change:
    later weeks in which the rows look different (the order completes, a refund, a review),
    plus the injected problems (late arrival, duplicate, backfill)."""
    origin = batch.batch_no
    late = None if plan.is_duplicate else _late_arrival(config, ids.order, origin)
    b = origin if late is None else late[0]
    _apply_cutoff(story, plan, config.cutoff(b))
    rows = _rows(config, world, plan, story, ids)
    seen = {_key(r): r for r in rows}  # rows as generated: what later versions are compared to
    order_key = _key(rows[0])
    written, last_week = rows[0], b  # the order row as stored, and the week it last changed

    if late is None:
        batch.order_items.extend(items)
        for row in rows:
            batch.add(row)
        if plan.is_duplicate:  # answer key only: the row is already in this batch
            batch.changes.append(
                SourceChange(DUPLICATE_ORDER, "upsert", origin, origin, rows[0].updated_at, rows[0])
            )
    else:  # the tablet syncs in week b: every row arrives then, stamped with the sync time
        sync_at = late[1]
        for row in [*items, *rows]:
            synced = replace(row, updated_at=max(row.updated_at, sync_at))
            batch.changes.append(
                SourceChange(LATE_ARRIVAL, "upsert", origin, b, synced.updated_at, synced)
            )
            if _key(row) == order_key:
                written = synced

    while b < config.batch_count and story.last_event_at > config.cutoff(b):
        b += 1
        floor = config.cutoff(b - 1)
        _apply_cutoff(story, plan, config.cutoff(b))
        for row in _rows(config, world, plan, story, ids):
            key = _key(row)
            if seen.get(key) == row:
                continue
            if row.updated_at <= floor:  # an extract after week b-1 could never see it
                raise ValueError(f"{key} changes in batch {b} but updated_at {row.updated_at}")
            batch.changes.append(
                SourceChange(ORDER_LIFECYCLE, "upsert", origin, b, row.updated_at, row)
            )
            seen[key] = row
            if key == order_key:
                written, last_week = row, b

    change = _backfill(config, origin, written, last_week)
    if change is not None:
        batch.changes.append(change)


def _rows(
    config: GenerationConfig,
    world: World,
    plan: OrderPlan,
    story: OrderStory,
    ids: _OrderIds,
) -> list[Order | Payment | Delivery | Review]:
    """The order's rows (not its items) in the plan's current visible state."""
    city = world.city_by_id[plan.address.city_id]
    rows: list[Order | Payment | Delivery | Review] = [_order_row(world, plan, ids.order)]
    rows.extend(
        build_payments(
            ids.order,
            plan.total_amount,
            city.country.default_currency,
            plan.attempts,
            ids.payments[: len(plan.attempts)],
            config.seed,
        )
    )
    if plan.delivery is not None:
        rows.append(build_delivery(ids.delivery, ids.order, plan.delivery))
    rows.extend(
        build_reviews(
            ids.order,
            plan.customer.customer_id,
            [story.reviews[i] for i in plan.review_index],
            [ids.reviews[i] for i in plan.review_index],
        )
    )
    return rows


# ---- injected problems (decided per order from the seed, so re-runs pick the same orders) ----

BACKFILL_RUN_AT = timedelta(hours=2)  # the correction job runs Monday 02:00, as one UPDATE
BACKFILL_RATE_DELTA = Decimal("0.5")  # percentage points of commission that were missing
BACKFILL_LAG_WEEKS = 4  # finance notices a month after the window closes


def _chance(seed: int, *labels: object) -> float:
    """A uniform number in [0, 1) fixed by (seed, labels)."""
    return stable_seed(seed, *labels) / 2**64


def _late_arrival(
    config: GenerationConfig, order_id: int, origin: int
) -> tuple[int, datetime] | None:
    """Late-arriving data: the restaurant tablet was offline and syncs 1-2 weeks later.
    Returns (week of the sync, sync time) or None."""
    seed, rate = config.seed, config.problems.late_arrival_rate
    if not rate or _chance(seed, LATE_ARRIVAL, order_id) >= rate:
        return None
    week = origin + (1 if _chance(seed, LATE_ARRIVAL, "weeks", order_id) < 0.7 else 2)
    if week > config.batch_count:
        return None
    start = config.batch_bounds(week)[0]
    return week, start + (config.cutoff(week) - start) * _chance(seed, LATE_ARRIVAL, "at", order_id)


def _backfill(
    config: GenerationConfig, origin: int, row: Order, last_week: int
) -> SourceChange | None:
    """Backfill: finance re-rates the commission of delivered Nigerian orders placed in the
    window. One UPDATE statement, so every corrected row gets the same updated_at."""
    problems = config.problems
    if (
        row.country_code != "NG"
        or row.order_status not in {"delivered", "refunded"}
        or not row.commission_rate
    ):
        return None
    for week in problems.backfill_batches:
        window_end = week - BACKFILL_LAG_WEEKS
        if window_end - problems.backfill_window < origin <= window_end and last_week < week:
            at = config.batch_bounds(week)[0] + BACKFILL_RUN_AT
            rate = row.commission_rate + BACKFILL_RATE_DELTA
            amount = money(row.vendor_commission_amount * rate / row.commission_rate)
            fixed = replace(
                row, commission_rate=rate, vendor_commission_amount=amount, updated_at=at
            )
            return SourceChange(BACKFILL, "upsert", origin, week, at, fixed)
    return None


def _order_row(world: World, plan: OrderPlan, order_id: int) -> Order:
    r = plan.restaurant
    country = r.country_code
    city = world.city_by_id[plan.address.city_id]
    tax = world.tax_by_country[country]
    service = world.service_charge_by_country[country]
    commission = world.commission_by_country_tier[(country, r.restaurant_tier)]
    fee = world.fee_config_by_zone[plan.neighborhood.delivery_zone_id]
    return Order(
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
        rider_tip=plan.rider_tip,
    )
