"""Persistent state and checkpoint management for Chowdeck data generation.

Responsibilities:
- Persist generation progress across restarts.
- Allocate unique, non-overlapping synthetic record IDs, and hand a retried batch the SAME IDs.
- Track generated record counts and completed batches.
- Track completed generation steps.
- Maintain a monotonic simulation clock.
- Refuse to resume a run whose generation settings have changed.
- Write state atomically to protect against interrupted writes.

Only one generator process should use a given state file at a time.

Typical batch flow. The batch_id must be identical on every retry (for example "b0007"
or "b0007-c0003"):

    if not state.is_batch_recorded("orders", batch_id):
        ids = state.allocate_ids("orders", n, batch_id=batch_id)  # same range on a retry
        ...generate and load n rows using ids...
        state.record_batch("orders", n, batch_id)

Because a retried batch receives the same IDs, a run that crashed and was resumed produces
exactly the data an uninterrupted run would have, and reloading a batch is idempotent.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
import uuid

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import GenerationConfig


STATE_SCHEMA_VERSION = 2

ENTITY_NAMES = (
    "countries",
    "cities",
    "neighborhoods",
    "delivery_zones",
    "market_launches",
    "tax_configs",
    "delivery_fee_configs",
    "restaurant_commission_configs",
    "service_charge_configs",
    "customers",
    "customer_addresses",
    "restaurants",
    "menu_items",
    "riders",
    "orders",
    "order_items",
    "payments",
    "deliveries",
    "reviews",
)


class StateError(Exception):
    """Base exception for generation-state errors."""


class StateFileError(StateError):
    """Raised when the state file cannot be read or validated."""


class StateConfigurationError(StateError):
    """Raised when a saved state conflicts with the active configuration."""


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def serialize_datetime(value: datetime) -> str:
    """Serialize a timezone-aware datetime."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware.")

    return value.astimezone(UTC).isoformat()


def parse_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime and normalize it to UTC."""
    parsed = datetime.fromisoformat(value)

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Saved datetime must include timezone information.")

    return parsed.astimezone(UTC)


def _default_next_ids() -> dict[str, int]:
    """Create initial ID counters for every generated entity."""
    return {entity: 1 for entity in ENTITY_NAMES}


def _default_generated_counts() -> dict[str, int]:
    """Create initial generated-record counters."""
    return {entity: 0 for entity in ENTITY_NAMES}


def _replace_atomic(source: Path, destination: Path, attempts: int = 8) -> None:
    """os.replace with a short retry.

    On Windows the replace can fail with PermissionError for a moment when antivirus,
    the search indexer or OneDrive (common on Desktop / Documents) has the file open.
    """
    for attempt in range(attempts):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def _fsync_directory(directory: Path) -> None:
    """Best effort: make the rename itself durable. Not possible on Windows."""
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


@dataclass(slots=True)
class GenerationState:
    """Persistent state for a Chowdeck synthetic data generation run."""

    state_file: Path
    run_id: str
    seed: int
    profile: str

    simulation_start: datetime
    simulation_end: datetime
    simulation_time: datetime

    created_at: datetime
    updated_at: datetime

    next_ids: dict[str, int] = field(default_factory=_default_next_ids)
    generated_counts: dict[str, int] = field(
        default_factory=_default_generated_counts
    )
    completed_batches: dict[str, int] = field(default_factory=dict)
    completed_steps: list[str] = field(default_factory=list)

    # "<entity>:<batch_id>" -> number of rows recorded. Every completed batch, not just the last.
    last_batch_ids: dict[str, str] = field(default_factory=dict)
    # "<entity>:<batch_id>" -> [first_id, count]. A retried batch gets the same range back.
    id_reservations: dict[str, list[int]] = field(default_factory=dict)
    checkpoints: dict[str, str] = field(default_factory=dict)

    # Generation-affecting settings at the start of the run (see GenerationConfig.fingerprint_payload).
    config_snapshot: dict[str, Any] = field(default_factory=dict)

    schema_version: int = STATE_SCHEMA_VERSION

    _lock: threading.RLock = field(
        default_factory=threading.RLock,
        repr=False,
        compare=False,
    )

    @classmethod
    def create(
        cls,
        config: GenerationConfig,
        state_file: Path | None = None,
    ) -> GenerationState:
        """Create a new generation state."""
        destination = (
            Path(state_file)
            if state_file is not None
            else config.output_dir / "generation_state.json"
        )

        destination.parent.mkdir(parents=True, exist_ok=True)

        if destination.exists():
            raise StateFileError(
                f"State file already exists: {destination}. "
                "Load the existing state or explicitly move it before "
                "starting a new generation run."
            )

        now = utc_now()

        state = cls(
            state_file=destination,
            run_id=str(uuid.uuid4()),
            seed=config.seed,
            profile=config.profile.value,
            simulation_start=config.simulation_start,
            simulation_end=config.simulation_end,
            simulation_time=config.simulation_start,
            created_at=now,
            updated_at=now,
            config_snapshot=config.fingerprint_payload(),
        )

        state.save()
        return state

    @classmethod
    def load(
        cls,
        config: GenerationConfig,
        state_file: Path | None = None,
    ) -> GenerationState:
        """Load an existing state file and validate its configuration."""
        source = (
            Path(state_file)
            if state_file is not None
            else config.output_dir / "generation_state.json"
        )

        if not source.exists():
            raise StateFileError(
                f"No generation state found at: {source}. "
                "Create a new state before loading."
            )

        try:
            with source.open("r", encoding="utf-8") as file:
                payload = json.load(file)

            state = cls.from_dict(payload, source)

        except StateError:
            raise
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise StateFileError(
                f"Could not load generation state from {source}: {exc}"
            ) from exc

        state.validate_configuration(config)
        return state

    @classmethod
    def from_dict(
        cls,
        payload: dict[str, Any],
        state_file: Path,
    ) -> GenerationState:
        """Reconstruct a state object from serialized JSON."""
        version = payload.get("schema_version")

        if version != STATE_SCHEMA_VERSION:
            raise StateFileError(
                f"Unsupported state schema version: {version}. "
                f"Expected {STATE_SCHEMA_VERSION}."
            )

        next_ids = payload["next_ids"]
        generated_counts = payload["generated_counts"]

        if not isinstance(next_ids, dict):
            raise StateFileError("'next_ids' must be a JSON object.")

        if not isinstance(generated_counts, dict):
            raise StateFileError("'generated_counts' must be a JSON object.")

        config_snapshot = payload["config_snapshot"]

        if not isinstance(config_snapshot, dict):
            raise StateFileError("'config_snapshot' must be a JSON object.")

        state = cls(
            state_file=state_file,
            run_id=payload["run_id"],
            seed=int(payload["seed"]),
            profile=payload["profile"],
            simulation_start=parse_datetime(payload["simulation_start"]),
            simulation_end=parse_datetime(payload["simulation_end"]),
            simulation_time=parse_datetime(payload["simulation_time"]),
            created_at=parse_datetime(payload["created_at"]),
            updated_at=parse_datetime(payload["updated_at"]),
            next_ids={
                entity: int(next_ids.get(entity, 1))
                for entity in ENTITY_NAMES
            },
            generated_counts={
                entity: int(generated_counts.get(entity, 0))
                for entity in ENTITY_NAMES
            },
            completed_batches={
                str(key): int(value)
                for key, value in payload.get("completed_batches", {}).items()
            },
            completed_steps=list(payload.get("completed_steps", [])),
            last_batch_ids=dict(payload.get("last_batch_ids", {})),
            id_reservations={
                str(key): [int(value[0]), int(value[1])]
                for key, value in payload.get("id_reservations", {}).items()
            },
            checkpoints=dict(payload.get("checkpoints", {})),
            config_snapshot=config_snapshot,
            schema_version=version,
        )

        state._validate_internal_state()
        return state

    def validate_configuration(self, config: GenerationConfig) -> None:
        """Ensure a saved run is resumed with compatible settings."""
        if self.seed != config.seed:
            raise StateConfigurationError(
                f"Saved seed is {self.seed}, but current seed is {config.seed}."
            )

        if self.profile != config.profile.value:
            raise StateConfigurationError(
                f"Saved profile is {self.profile}, but current profile is "
                f"{config.profile.value}."
            )

        if self.simulation_start != config.simulation_start:
            raise StateConfigurationError(
                "Simulation start does not match the saved generation run."
            )

        if self.simulation_end != config.simulation_end:
            raise StateConfigurationError(
                "Simulation end does not match the saved generation run."
            )

        current = config.fingerprint_payload()

        if current != self.config_snapshot:
            changed = sorted(
                key
                for key in current.keys() | self.config_snapshot.keys()
                if current.get(key) != self.config_snapshot.get(key)
            )
            raise StateConfigurationError(
                "Generation settings changed since this run started: "
                f"{', '.join(changed)}. Resume with the original settings, "
                "or move the state file and start a new run."
            )

    def _validate_internal_state(self) -> None:
        """Validate counters and simulation timestamps."""
        if self.simulation_end <= self.simulation_start:
            raise StateFileError("Invalid simulation date range.")

        if not (
            self.simulation_start
            <= self.simulation_time
            <= self.simulation_end
        ):
            raise StateFileError(
                "Saved simulation_time falls outside the simulation range."
            )

        for entity in ENTITY_NAMES:
            next_id = self.next_ids.get(entity)
            generated_count = self.generated_counts.get(entity)

            if next_id is None or next_id < 1:
                raise StateFileError(
                    f"Invalid next ID for entity '{entity}'."
                )

            if generated_count is None or generated_count < 0:
                raise StateFileError(
                    f"Invalid generated count for entity '{entity}'."
                )

        for entity, batch_count in self.completed_batches.items():
            if batch_count < 0:
                raise StateFileError(
                    f"Invalid completed batch count for '{entity}'."
                )

        for key, (first_id, count) in self.id_reservations.items():
            entity = key.split(":", 1)[0]

            if entity not in self.next_ids:
                raise StateFileError(f"ID reservation '{key}' names an unknown entity.")

            if first_id < 1 or count < 1 or first_id + count > self.next_ids[entity]:
                raise StateFileError(
                    f"ID reservation '{key}' lies outside the IDs allocated for '{entity}'."
                )

    def to_dict(self) -> dict[str, Any]:
        """Convert the current state into a JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "seed": self.seed,
            "profile": self.profile,
            "simulation_start": serialize_datetime(self.simulation_start),
            "simulation_end": serialize_datetime(self.simulation_end),
            "simulation_time": serialize_datetime(self.simulation_time),
            "created_at": serialize_datetime(self.created_at),
            "updated_at": serialize_datetime(self.updated_at),
            "config_snapshot": self.config_snapshot,
            "next_ids": self.next_ids,
            "generated_counts": self.generated_counts,
            "completed_batches": self.completed_batches,
            "completed_steps": self.completed_steps,
            "last_batch_ids": self.last_batch_ids,
            "id_reservations": self.id_reservations,
            "checkpoints": self.checkpoints,
        }

    def save(self) -> None:
        """Atomically persist the current state to disk.

        Writes a temporary file, flushes it to disk, then swaps it into place, so a crash
        leaves either the old complete file or the new complete file, never half of one.
        Each save rewrites the whole file: allocate IDs per chunk, not per row.
        """
        with self._lock:
            self.updated_at = utc_now()

            self.state_file.parent.mkdir(parents=True, exist_ok=True)

            temporary_file = self.state_file.with_name(
                f".{self.state_file.name}.{uuid.uuid4().hex}.tmp"
            )

            try:
                with temporary_file.open("w", encoding="utf-8") as file:
                    json.dump(
                        self.to_dict(),
                        file,
                        indent=2,
                        ensure_ascii=False,
                    )
                    file.write("\n")
                    file.flush()
                    os.fsync(file.fileno())

                _replace_atomic(temporary_file, self.state_file)
                _fsync_directory(self.state_file.parent)

            except OSError as exc:
                with contextlib.suppress(OSError):
                    temporary_file.unlink(missing_ok=True)
                raise StateFileError(
                    f"Could not save generation state: {exc}"
                ) from exc

    def _persist(self, undo: Callable[[], None]) -> None:
        """Save, and if that fails put the in-memory state back so it matches the disk."""
        try:
            self.save()
        except StateFileError:
            undo()
            raise

    @staticmethod
    def _batch_key(entity: str, batch_id: str) -> str:
        if not batch_id.strip():
            raise ValueError("batch_id cannot be empty.")
        return f"{entity}:{batch_id}"

    def allocate_ids(
        self,
        entity: str,
        count: int,
        batch_id: str | None = None,
    ) -> range:
        """Reserve a consecutive range of IDs and persist before returning.

        Example:
            range(1, 101) reserves IDs 1 through 100.

        Pass a stable ``batch_id`` and a retry of that batch receives the same range
        instead of a new one. Without ``batch_id`` every call reserves fresh IDs.
        """
        self._validate_entity(entity)

        if count < 1:
            raise ValueError("ID allocation count must be at least 1.")

        key = self._batch_key(entity, batch_id) if batch_id is not None else None

        with self._lock:
            if key is not None and key in self.id_reservations:
                first_reserved, reserved_count = self.id_reservations[key]

                if reserved_count != count:
                    raise StateError(
                        f"Batch '{batch_id}' already reserved {reserved_count} '{entity}' IDs, "
                        f"but {count} were requested. A retried batch must ask for the same number."
                    )

                return range(first_reserved, first_reserved + reserved_count)

            first_id = self.next_ids[entity]
            self.next_ids[entity] = first_id + count

            if key is not None:
                self.id_reservations[key] = [first_id, count]

            def undo() -> None:
                self.next_ids[entity] = first_id
                if key is not None:
                    self.id_reservations.pop(key, None)

            # Persist the reservation before IDs are handed to the caller.
            self._persist(undo)

            return range(first_id, first_id + count)

    def allocate_id(self, entity: str) -> int:
        """Reserve and return one ID."""
        return self.allocate_ids(entity, 1).start

    def sync_next_id(self, entity: str, next_id: int) -> None:
        """Move an ID counter forward without ever moving it backwards.

        Useful when resuming against a PostgreSQL database that already
        contains records generated by an earlier run.
        """
        self._validate_entity(entity)

        if next_id < 1:
            raise ValueError("next_id must be at least 1.")

        with self._lock:
            current = self.next_ids[entity]

            if next_id > current:
                self.next_ids[entity] = next_id
                self._persist(lambda: self.next_ids.__setitem__(entity, current))

    def is_batch_recorded(self, entity: str, batch_id: str) -> bool:
        """True if this batch already completed. Check BEFORE doing the work on a resume."""
        self._validate_entity(entity)
        return self._batch_key(entity, batch_id) in self.last_batch_ids

    def record_batch(
        self,
        entity: str,
        count: int,
        batch_id: str,
    ) -> bool:
        """Record a successfully completed batch.

        Returns False if the batch was already recorded. This prevents
        accidental double-counting when a batch is retried.

        The batch ID should be stable across retries.
        """
        self._validate_entity(entity)

        if count < 0:
            raise ValueError("Batch count cannot be negative.")

        key = self._batch_key(entity, batch_id)

        with self._lock:
            if key in self.last_batch_ids:
                return False

            previous_count = self.generated_counts[entity]
            previous_batches = self.completed_batches.get(entity, 0)

            self.generated_counts[entity] = previous_count + count
            self.completed_batches[entity] = previous_batches + 1
            self.last_batch_ids[key] = str(count)

            def undo() -> None:
                self.generated_counts[entity] = previous_count

                if previous_batches == 0:
                    self.completed_batches.pop(entity, None)
                else:
                    self.completed_batches[entity] = previous_batches

                self.last_batch_ids.pop(key, None)

            self._persist(undo)

            return True

    def mark_step_completed(self, step: str) -> None:
        """Mark a generation step as completed."""
        normalized = step.strip()

        if not normalized:
            raise ValueError("Step name cannot be empty.")

        with self._lock:
            if normalized not in self.completed_steps:
                self.completed_steps.append(normalized)
                self._persist(lambda: self.completed_steps.remove(normalized))

    def is_step_completed(self, step: str) -> bool:
        """Check whether a generation step has been completed."""
        return step in self.completed_steps

    def set_simulation_time(self, timestamp: datetime) -> None:
        """Advance the simulation clock without allowing time reversal."""
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Simulation timestamp must be timezone-aware.")

        normalized = timestamp.astimezone(UTC)

        with self._lock:
            if normalized < self.simulation_time:
                raise ValueError(
                    "Simulation time cannot move backwards."
                )

            if normalized > self.simulation_end:
                raise ValueError(
                    "Simulation time cannot exceed simulation_end."
                )

            previous = self.simulation_time
            self.simulation_time = normalized

            self._persist(lambda: setattr(self, "simulation_time", previous))

    def add_checkpoint(
        self,
        name: str,
        value: str | datetime,
    ) -> None:
        """Save a named checkpoint, such as a source watermark."""
        normalized_name = name.strip()

        if not normalized_name:
            raise ValueError("Checkpoint name cannot be empty.")

        checkpoint_value = (
            serialize_datetime(value)
            if isinstance(value, datetime)
            else str(value)
        )

        with self._lock:
            previous = self.checkpoints.get(normalized_name)

            self.checkpoints[normalized_name] = checkpoint_value

            def undo() -> None:
                if previous is None:
                    self.checkpoints.pop(normalized_name, None)
                else:
                    self.checkpoints[normalized_name] = previous

            self._persist(undo)

    def get_checkpoint(self, name: str) -> str | None:
        """Retrieve a named checkpoint."""
        return self.checkpoints.get(name)

    def get_generated_count(self, entity: str) -> int:
        """Return the number of successfully recorded generated records."""
        self._validate_entity(entity)
        return self.generated_counts[entity]

    def get_completed_batches(self, entity: str) -> int:
        """Return the number of successfully recorded batches."""
        self._validate_entity(entity)
        return self.completed_batches.get(entity, 0)

    def _validate_entity(self, entity: str) -> None:
        if entity not in ENTITY_NAMES:
            raise ValueError(
                f"Unknown entity '{entity}'. "
                f"Expected one of: {', '.join(ENTITY_NAMES)}"
            )

    def summary(self) -> dict[str, Any]:
        """Return a concise view of generation progress."""
        return {
            "run_id": self.run_id,
            "profile": self.profile,
            "seed": self.seed,
            "simulation_time": serialize_datetime(self.simulation_time),
            "generated_counts": dict(self.generated_counts),
            "completed_batches": dict(self.completed_batches),
            "completed_steps": list(self.completed_steps),
            "state_file": str(self.state_file),
        }