"""Generation configuration for the Chowdeck synthetic data platform.

One source of truth for everything that shapes a run: the volume profile
(SMALL, DEV, FULL, STRESS), the batch timeline, the markets in play, how
customers and addresses look, and how often the *pipeline* misbehaves.

Two kinds of data, kept strictly apart
--------------------------------------
* Source rows (what goes into PostgreSQL) are always valid. They must pass the
  validator in validation.py.
* Pipeline problems (duplicate events, out-of-order delivery, late arrivals,
  schema evolution, missing optional fields, failed batches, retries, backfills)
  are injected later, into the event / landing stream built FROM valid rows.
  They are never baked into the rows that are validated and loaded.

``PipelineProblems`` only stores the dials. The scenario / incremental / writer
layers read them.

Two different "batch" ideas, two different names
------------------------------------------------
* batch   : a time window of the simulation (``batch_count`` of them, each
            ``days_per_batch`` days long). This is the incremental-load unit.
* chunk   : how many rows are generated / written at once (``chunk_size``).
            This is a memory and throughput knob and has nothing to do with time.

Overrides, lowest to highest priority
-------------------------------------
    profile defaults  <  environment / .env (CHOWDECK_GEN_*)  <  explicit arguments

    config = load_config("dev", seed=7)        # env + overrides applied
    config = get_config("small")               # profile defaults only (no environment)

Determinism
-----------
The same profile + seed always produces the same data. Change ``seed`` for a
different but equally reproducible dataset.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

UTC = timezone.utc

# Simulated data ends on this date unless overridden; the start date is derived
# from the profile's horizon (batch_count * days_per_batch).
DEFAULT_END_DATE = date(2026, 11, 30)

# Must match the markets defined in reference_data.MARKETS (a country without a
# market definition has no cities, taxes or fees, so nothing could be generated).
SUPPORTED_COUNTRIES = ("NG", "GH", "KE", "ZA", "RW", "UG")

# These must stay in sync with the CHECK constraints in sql/postgres/003_constraints.sql,
# otherwise the generator would produce rows the database rejects.
CUSTOMER_STATUSES = frozenset({"active", "inactive", "suspended"})
SIGNUP_CHANNELS = frozenset({"ios", "android", "web"})


class Profile(str, Enum):
    SMALL = "small"
    DEV = "dev"
    LARGE = "large"
    FULL = "full"
    STRESS = "stress"


GenerationProfile = Profile  # alias so code written against the old name keeps working

DEFAULT_PROFILE = Profile.SMALL  # the safe default: a tiny run, never an accidental 10M-customer one

# Settings that change how a run is executed but not WHAT data it produces. They are left out of
# GenerationConfig.fingerprint_payload(). If your generators seed their random streams per chunk,
# chunk_size does change the data: remove it from this set.
_OUTPUT_NEUTRAL_FIELDS = frozenset({"chunk_size", "output_dir", "validate_records"})


# =============================================================================
# Validation helpers
# =============================================================================

def _check_probability(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be between 0 and 1")


def _check_weights(name: str, pairs: tuple[tuple[Any, float], ...], allowed: frozenset | None = None) -> None:
    if not pairs:
        raise ValueError(f"{name} must not be empty")
    if any(weight < 0 for _, weight in pairs) or sum(weight for _, weight in pairs) <= 0:
        raise ValueError(f"{name} needs non-negative weights with a positive total")
    if allowed is not None:
        unknown = {label for label, _ in pairs} - allowed
        if unknown:
            raise ValueError(f"{name} contains values the database would reject: {sorted(unknown)}")


# =============================================================================
# Volumes
# =============================================================================

@dataclass(frozen=True, slots=True)
class VolumeTargets:
    """Total entity counts across the whole run."""

    customers: int
    restaurants: int
    menu_items: int
    orders: int

    def __post_init__(self) -> None:
        for name in ("customers", "restaurants", "menu_items", "orders"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")
        if self.orders and not (self.customers and self.restaurants and self.menu_items):
            raise ValueError("orders need at least one customer, one restaurant and one menu item")
        if self.restaurants and self.menu_items < self.restaurants:
            raise ValueError("every restaurant needs at least one menu item (menu_items < restaurants)")


# =============================================================================
# Pipeline problems (dials only; consumed by the stream / writer layers)
# =============================================================================

@dataclass(frozen=True, slots=True)
class SchemaEvolution:
    """Columns that do not exist in events before ``batch_no``."""

    batch_no: int
    table: str
    columns: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.batch_no < 1:
            raise ValueError("schema evolution batch_no must be at least 1")
        if not self.columns:
            raise ValueError("schema evolution needs at least one column")


@dataclass(frozen=True, slots=True)
class PipelineProblems:
    duplicate_event_rate: float = 0.01        # event delivered twice
    out_of_order_rate: float = 0.02           # arrives before an earlier event
    late_arrival_rate: float = 0.01           # arrives in a later batch
    late_arrival_max_batches: int = 3
    missing_optional_field_rate: float = 0.01  # nullable field absent in payload
    batch_failure_rate: float = 0.03          # batch fails part-way, is retried
    retry_redelivery_rate: float = 0.02       # rows re-sent by a retry
    backfill_batches: tuple[int, ...] = ()    # batches reprocessed after the run
    schema_evolution: tuple[SchemaEvolution, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "duplicate_event_rate", "out_of_order_rate", "late_arrival_rate",
            "missing_optional_field_rate", "batch_failure_rate",
            "retry_redelivery_rate",
        ):
            _check_probability(name, getattr(self, name))
        if self.late_arrival_max_batches < 1:
            raise ValueError("late_arrival_max_batches must be at least 1")

    @classmethod
    def none(cls) -> "PipelineProblems":
        """A perfectly clean pipeline (useful for tests and baselines)."""
        return cls(
            duplicate_event_rate=0.0, out_of_order_rate=0.0, late_arrival_rate=0.0,
            late_arrival_max_batches=1, missing_optional_field_rate=0.0,
            batch_failure_rate=0.0, retry_redelivery_rate=0.0,
            backfill_batches=(), schema_evolution=(),
        )


# =============================================================================
# Entity settings
# =============================================================================

@dataclass(frozen=True, slots=True)
class CustomerSettings:
    status_weights: tuple[tuple[str, float], ...] = (
        ("active", 0.94), ("inactive", 0.05), ("suspended", 0.01),
    )
    channel_weights: tuple[tuple[str, float], ...] = (
        ("android", 0.52), ("ios", 0.38), ("web", 0.10),
    )
    min_age: int = 18
    max_age: int = 70
    p_email_verified: float = 0.70
    p_phone_verified: float = 0.97
    # Realistic NULL rates for genuinely optional columns.
    p_gender_null: float = 0.03
    p_gender_other: float = 0.015        # 'other' or 'prefer_not_to_say'
    p_dob_null: float = 0.05
    p_channel_null: float = 0.01
    p_neighborhood_null: float = 0.05

    def __post_init__(self) -> None:
        _check_weights("status_weights", self.status_weights, CUSTOMER_STATUSES)
        _check_weights("channel_weights", self.channel_weights, SIGNUP_CHANNELS)
        if not 0 <= self.min_age <= self.max_age:
            raise ValueError("ages must satisfy 0 <= min_age <= max_age")
        for name in (
            "p_email_verified", "p_phone_verified", "p_gender_null", "p_gender_other",
            "p_dob_null", "p_channel_null", "p_neighborhood_null",
        ):
            _check_probability(name, getattr(self, name))
        if self.p_gender_null + self.p_gender_other > 1.0:
            raise ValueError("p_gender_null + p_gender_other must not exceed 1")


@dataclass(frozen=True, slots=True)
class AddressSettings:
    addresses_per_customer_weights: tuple[tuple[int, float], ...] = (
        (1, 0.70), (2, 0.22), (3, 0.08),
    )
    max_addresses_per_customer: int = 5  # hard cap, including addresses saved later
    # Chance an existing customer saves a new address during a given batch.
    extra_address_rate_per_batch: float = 0.01
    p_landmark: float = 0.35
    p_flat_prefix: float = 0.25
    max_offset_km: float = 1.5           # scatter around the neighborhood centre

    def __post_init__(self) -> None:
        _check_weights("addresses_per_customer_weights", self.addresses_per_customer_weights)
        counts = [count for count, _ in self.addresses_per_customer_weights]
        if min(counts) < 1:
            raise ValueError("addresses_per_customer_weights must start at 1 address")
        if self.max_addresses_per_customer < max(counts):
            raise ValueError(
                f"max_addresses_per_customer ({self.max_addresses_per_customer}) is below the "
                f"largest count in addresses_per_customer_weights ({max(counts)})"
            )
        for name in ("extra_address_rate_per_batch", "p_landmark", "p_flat_prefix"):
            _check_probability(name, getattr(self, name))
        if self.max_offset_km <= 0:
            raise ValueError("max_offset_km must be positive")


# =============================================================================
# Top-level configuration
# =============================================================================

@dataclass(frozen=True, slots=True)
class GenerationConfig:
    profile: Profile
    seed: int
    volumes: VolumeTargets
    batch_count: int
    days_per_batch: int
    countries: tuple[str, ...]
    max_cities_per_country: int | None
    chunk_size: int = 10_000             # rows generated / written at once (not a time batch)
    end_date: date = DEFAULT_END_DATE
    growth: float = 2.0                  # later batches are up to (1+growth)x bigger
    initial_supply_fraction: float = 0.35  # share of restaurants/menu in batch 1
    customers: CustomerSettings = field(default_factory=CustomerSettings)
    addresses: AddressSettings = field(default_factory=AddressSettings)
    problems: PipelineProblems = field(default_factory=PipelineProblems)
    output_dir: Path = Path("data/generated")
    validate_records: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.profile, Profile):
            raise ValueError("profile must be a Profile")
        if self.seed < 0:
            raise ValueError("seed cannot be negative")
        if self.batch_count < 1:
            raise ValueError("batch_count must be at least 1")
        if self.days_per_batch < 1:
            raise ValueError("days_per_batch must be at least 1")
        if self.chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")
        if self.max_cities_per_country is not None and self.max_cities_per_country < 1:
            raise ValueError("max_cities_per_country must be at least 1 (or None for all)")
        if isinstance(self.end_date, datetime) or not isinstance(self.end_date, date):
            raise ValueError("end_date must be a datetime.date (not a datetime)")
        if self.growth < 0:
            raise ValueError("growth must not be negative")
        _check_probability("initial_supply_fraction", self.initial_supply_fraction)

        # Normalise inputs that commonly arrive as lists / strings (env vars, overrides).
        countries = tuple(dict.fromkeys(c.strip().upper() for c in self.countries))
        if not countries:
            raise ValueError("At least one country is required")
        unsupported = [c for c in countries if c not in SUPPORTED_COUNTRIES]
        if unsupported:
            raise ValueError(f"Unsupported countries {unsupported}; choose from {list(SUPPORTED_COUNTRIES)}")
        object.__setattr__(self, "countries", countries)
        object.__setattr__(self, "output_dir", Path(self.output_dir))

        for change in self.problems.schema_evolution:
            if not 1 <= change.batch_no <= self.batch_count:
                raise ValueError(
                    f"schema evolution batch {change.batch_no} is outside 1..{self.batch_count}"
                )
        for batch_no in self.problems.backfill_batches:
            if not 1 <= batch_no <= self.batch_count:
                raise ValueError(f"backfill batch {batch_no} is outside 1..{self.batch_count}")

    # -- timeline -------------------------------------------------------------

    @property
    def horizon_days(self) -> int:
        return self.batch_count * self.days_per_batch

    @property
    def start_date(self) -> date:
        return self.end_date - timedelta(days=self.horizon_days)

    @property
    def start_at(self) -> datetime:
        return datetime(self.start_date.year, self.start_date.month, self.start_date.day, tzinfo=UTC)

    @property
    def batch_window(self) -> timedelta:
        return timedelta(days=self.days_per_batch)

    @property
    def simulation_start(self) -> datetime:
        """Start of the simulated period (UTC, inclusive)."""
        return self.start_at

    @property
    def simulation_end(self) -> datetime:
        """End of the simulated period (UTC, exclusive): midnight at the start of ``end_date``."""
        return datetime(self.end_date.year, self.end_date.month, self.end_date.day, tzinfo=UTC)

    @property
    def simulation_duration_seconds(self) -> float:
        return (self.simulation_end - self.simulation_start).total_seconds()

    def batch_bounds(self, batch_no: int) -> tuple[datetime, datetime]:
        """Half-open time window ``[start, end)`` covered by batch ``batch_no`` (1-based)."""
        if not 1 <= batch_no <= self.batch_count:
            raise ValueError(f"batch_no must be between 1 and {self.batch_count}")
        start = self.start_at + (batch_no - 1) * self.batch_window
        return start, start + self.batch_window

    # -- convenient read-only views --------------------------------------------

    @property
    def customer_count(self) -> int:
        return self.volumes.customers

    @property
    def max_addresses_per_customer(self) -> int:
        return self.addresses.max_addresses_per_customer

    @property
    def estimated_customer_chunks(self) -> int:
        """How many chunks it takes to generate all customers."""
        return -(-self.volumes.customers // self.chunk_size)

    def fingerprint_payload(self) -> dict[str, Any]:
        """The settings that decide WHAT data is generated, as plain JSON-safe values.

        state.py stores this when a run starts and refuses to resume if it has changed,
        so a half-finished run can never be continued with different volumes, markets or seed.
        """
        raw = asdict(self)
        for name in _OUTPUT_NEUTRAL_FIELDS:
            raw.pop(name)
        return json.loads(json.dumps(raw, sort_keys=True, default=str))

    def summary(self) -> dict[str, Any]:
        return {
            "profile": self.profile.value,
            "seed": self.seed,
            "customers": self.volumes.customers,
            "restaurants": self.volumes.restaurants,
            "menu_items": self.volumes.menu_items,
            "orders": self.volumes.orders,
            "batches": self.batch_count,
            "days_per_batch": self.days_per_batch,
            "chunk_size": self.chunk_size,
            "start": self.start_date.isoformat(),
            "end": self.end_date.isoformat(),
            "countries": list(self.countries),
            "validate_records": self.validate_records,
            "output_dir": str(self.output_dir),
        }


# =============================================================================
# Profiles
# =============================================================================

_ALL_COUNTRIES = SUPPORTED_COUNTRIES

# Dials are slightly higher on SMALL so problems are easy to see in a tiny run.
_SMALL_PROBLEMS = PipelineProblems(
    duplicate_event_rate=0.02,
    out_of_order_rate=0.03,
    late_arrival_rate=0.02,
    late_arrival_max_batches=2,
    missing_optional_field_rate=0.02,
    batch_failure_rate=0.10,
    retry_redelivery_rate=0.03,
    backfill_batches=(4,),
    schema_evolution=(
        SchemaEvolution(3, "customers", ("city_id", "neighborhood_id")),
        SchemaEvolution(6, "orders", ("tax_rate", "commission_rate")),
    ),
)

_DEV_PROBLEMS = PipelineProblems(
    backfill_batches=(10, 30),
    schema_evolution=(
        SchemaEvolution(8, "customers", ("city_id", "neighborhood_id")),
        SchemaEvolution(20, "orders", ("tax_rate", "commission_rate")),
    ),
)

_LARGE_PROBLEMS = PipelineProblems(
    backfill_batches=(12, 36),
    schema_evolution=(
        SchemaEvolution(10, "customers", ("city_id", "neighborhood_id")),
        SchemaEvolution(26, "orders", ("tax_rate", "commission_rate")),
    ),
)

_FULL_PROBLEMS = PipelineProblems(
    backfill_batches=(20, 60),
    schema_evolution=(
        SchemaEvolution(15, "customers", ("city_id", "neighborhood_id")),
        SchemaEvolution(40, "orders", ("tax_rate", "commission_rate")),
    ),
)

_STRESS_PROBLEMS = PipelineProblems(
    backfill_batches=(30, 90),
    schema_evolution=(
        SchemaEvolution(20, "customers", ("city_id", "neighborhood_id")),
        SchemaEvolution(60, "orders", ("tax_rate", "commission_rate")),
    ),
)

PROFILE_DEFAULTS: dict[Profile, dict[str, Any]] = {
    Profile.SMALL: dict(
        volumes=VolumeTargets(1_000, 100, 5_000, 20_000),
        batch_count=12, days_per_batch=7, chunk_size=100,
        countries=("NG", "GH"), max_cities_per_country=2,
        problems=_SMALL_PROBLEMS,
    ),
    Profile.DEV: dict(
        volumes=VolumeTargets(10_000, 1_000, 50_000, 500_000),
        batch_count=52, days_per_batch=7, chunk_size=1_000,
        countries=("NG", "GH", "KE", "ZA"), max_cities_per_country=3,
        problems=_DEV_PROBLEMS,
    ),
    # The portfolio profile: half a million real-looking customers in all six markets over a
    # year, small enough for a laptop (Postgres ~ several GB) and big enough for Spark to matter.
    Profile.LARGE: dict(
        volumes=VolumeTargets(500_000, 3_000, 150_000, 3_000_000),
        batch_count=52, days_per_batch=7, chunk_size=10_000,
        countries=_ALL_COUNTRIES, max_cities_per_country=None,
        problems=_LARGE_PROBLEMS,
    ),
    Profile.FULL: dict(
        volumes=VolumeTargets(2_000_000, 5_000, 250_000, 20_000_000),
        batch_count=104, days_per_batch=7, chunk_size=10_000,
        countries=_ALL_COUNTRIES, max_cities_per_country=None,
        problems=_FULL_PROBLEMS,
    ),
    Profile.STRESS: dict(
        volumes=VolumeTargets(10_000_000, 20_000, 1_000_000, 50_000_000),
        batch_count=156, days_per_batch=7, chunk_size=50_000,
        countries=_ALL_COUNTRIES, max_cities_per_country=None,
        problems=_STRESS_PROBLEMS,
    ),
}


def _parse_profile(value: str | Profile) -> Profile:
    if isinstance(value, Profile):
        return value
    try:
        return Profile(str(value).strip().lower())
    except ValueError:
        choices = ", ".join(p.value for p in Profile)
        raise ValueError(f"Invalid generation profile {value!r}. Choose from: {choices}") from None


def get_config(
    profile: str | Profile = DEFAULT_PROFILE,
    *,
    seed: int = 42,
    end_date: date | None = None,
    **overrides: Any,
) -> GenerationConfig:
    """Build a configuration from a profile's defaults. Does not read the environment.

    Any ``GenerationConfig`` field can be overridden, e.g.
    ``get_config("small", problems=PipelineProblems.none())``.
    """
    profile = _parse_profile(profile)
    params: dict[str, Any] = dict(PROFILE_DEFAULTS[profile])
    params.update(overrides)
    if end_date is not None:
        params["end_date"] = end_date
    return GenerationConfig(profile=profile, seed=seed, **params)


# =============================================================================
# Environment layer (CHOWDECK_GEN_*, also read from .env)
# =============================================================================

class _GenerationEnv(BaseSettings):
    """Typed view of the CHOWDECK_GEN_* variables. Anything unset stays None."""

    model_config = SettingsConfigDict(
        env_prefix="CHOWDECK_GEN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # a blank value in .env counts as "not set"
    )

    profile: Profile | None = None
    seed: int | None = Field(default=None, ge=0)
    end_date: date | None = None
    batch_count: int | None = Field(default=None, ge=1)
    days_per_batch: int | None = Field(default=None, ge=1)
    chunk_size: int | None = Field(default=None, ge=1)

    # CUSTOMER_COUNT and VALIDATE are the names the older config used; both still work.
    customers: int | None = Field(
        default=None, ge=0,
        validation_alias=AliasChoices("CHOWDECK_GEN_CUSTOMERS", "CHOWDECK_GEN_CUSTOMER_COUNT"),
    )
    restaurants: int | None = Field(default=None, ge=0)
    menu_items: int | None = Field(default=None, ge=0)
    orders: int | None = Field(default=None, ge=0)
    max_addresses: int | None = Field(default=None, ge=1)

    countries: str | None = None  # comma separated, e.g. "NG,GH"
    output_dir: Path | None = None
    validate_records: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("CHOWDECK_GEN_VALIDATE", "CHOWDECK_GEN_VALIDATE_RECORDS"),
    )

    @field_validator("profile", mode="before")
    @classmethod
    def _profile_any_case(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


def load_config(
    profile: str | Profile | None = None,
    *,
    seed: int | None = None,
    end_date: date | None = None,
    **overrides: Any,
) -> GenerationConfig:
    """Build a configuration from profile defaults, then the environment, then explicit arguments.

    Precedence: explicit arguments > CHOWDECK_GEN_* environment / .env > profile defaults.
    With no profile given anywhere, the SMALL profile is used.
    Passing ``volumes=`` or ``addresses=`` replaces the whole object, including any
    per-field values set in the environment.
    """
    env = _GenerationEnv()
    chosen = _parse_profile(profile if profile is not None else (env.profile or DEFAULT_PROFILE))

    from_env: dict[str, Any] = {
        key: value
        for key, value in {
            "batch_count": env.batch_count,
            "days_per_batch": env.days_per_batch,
            "chunk_size": env.chunk_size,
            "output_dir": env.output_dir,
            "validate_records": env.validate_records,
        }.items()
        if value is not None
    }
    if env.countries:
        from_env["countries"] = tuple(c for c in env.countries.replace(" ", "").split(",") if c)

    volume_env = {
        name: getattr(env, name)
        for name in ("customers", "restaurants", "menu_items", "orders")
        if getattr(env, name) is not None
    }
    if volume_env:
        from_env["volumes"] = replace(PROFILE_DEFAULTS[chosen]["volumes"], **volume_env)
    if env.max_addresses is not None:
        from_env["addresses"] = replace(AddressSettings(), max_addresses_per_customer=env.max_addresses)

    return get_config(
        chosen,
        seed=seed if seed is not None else (env.seed if env.seed is not None else 42),
        end_date=end_date if end_date is not None else env.end_date,
        **{**from_env, **overrides},
    )