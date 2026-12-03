"""Versioned PostgreSQL SQL migrations (sql/postgres/NNN_name.sql).

    python migration.py status
    python migration.py up [--dry-run] [--dir DIR]

Rules: one runner at a time (advisory lock); applied files are checksum-protected
and must never change; new files need a higher version; each migration and its
history row commit in one transaction (full rollback on failure).
Uses a direct connection, not the app pool.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg

from ..databases.database import (
    DatabaseSettings,
    get_database_settings,
)

logger = logging.getLogger(__name__)

DEFAULT_DIR = Path("sql/postgres")
LOCK_KEY = 7_265_012_345  # advisory lock key, used only by the runner
FILENAME = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version       TEXT        PRIMARY KEY,
    checksum      TEXT        NOT NULL,
    applied_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    execution_ms  INTEGER     NOT NULL
)
"""


class MigrationError(RuntimeError):
    """Raised when a migration cannot be applied safely."""


def _number(version: str) -> int:
    return int(version.split("_", 1)[0])


@dataclass(frozen=True)
class Migration:
    version: str
    sql: str
    checksum: str

    @property
    def number(self) -> int:
        return _number(self.version)


def discover(directory: Path | str = DEFAULT_DIR) -> list[Migration]:
    """Find, validate and sort migration files."""
    directory = Path(directory)
    if not directory.is_dir():
        raise MigrationError(f"Migrations directory not found: {directory.resolve()}")

    migrations = []
    for path in directory.glob("*.sql"):
        if not FILENAME.match(path.name):
            raise MigrationError(
                f"Invalid migration filename: {path.name} (expected NNN_name.sql, lowercase)"
            )
        text = path.read_text(encoding="utf-8")
        migrations.append(
            Migration(path.stem, text, hashlib.sha256(text.encode("utf-8")).hexdigest())
        )

    migrations.sort(key=lambda m: m.number)
    numbers = [m.number for m in migrations]
    if len(numbers) != len(set(numbers)):
        raise MigrationError("Two migration files share the same numeric version")
    return migrations


def plan(migrations: list[Migration], applied: dict[str, str]) -> list[Migration]:
    """Validate history and return pending migrations."""
    by_version = {m.version: m for m in migrations}

    for version, checksum in applied.items():
        m = by_version.get(version)
        if m is None:
            raise MigrationError(f"{version} was applied but its migration file is missing")
        if m.checksum != checksum:
            raise MigrationError(
                f"{version} was modified after being applied; add a new migration instead"
            )

    pending = [m for m in migrations if m.version not in applied]

    # Reject out-of-order files (e.g. 002_new.sql added after 003 was applied).
    if applied and pending:
        newest = max(_number(v) for v in applied)
        late = [m.version for m in pending if m.number < newest]
        if late:
            raise MigrationError(
                f"Out-of-order migration(s) older than the newest applied migration: {late}"
            )
    return pending


def _table_exists(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT to_regclass('public.schema_migrations')").fetchone()
    return row[0] is not None


def _get_applied(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT version, checksum FROM public.schema_migrations ORDER BY version"
    ).fetchall()
    return {version: checksum for version, checksum in rows}


def _apply(conn: psycopg.Connection, m: Migration) -> None:
    """Apply one migration and record it in the same transaction."""
    started = time.perf_counter()
    try:
        with conn.transaction():
            conn.execute(m.sql)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            conn.execute(
                "INSERT INTO public.schema_migrations (version, checksum, execution_ms) "
                "VALUES (%s, %s, %s)",
                (m.version, m.checksum, elapsed_ms),
            )
    except psycopg.Error as exc:
        raise MigrationError(f"{m.version} failed: {exc}") from exc
    logger.info("Applied %s (%d ms)", m.version, elapsed_ms)


def migrate(
    settings: DatabaseSettings | None = None,
    directory: Path | str = DEFAULT_DIR,
    *,
    dry_run: bool = False,
) -> list[str]:
    """Apply pending migrations; returns versions applied (or that would be)."""
    settings = settings or get_database_settings()
    migrations = discover(directory)

    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        if dry_run:  # read-only: no lock, no table creation
            applied = _get_applied(conn) if _table_exists(conn) else {}
            return [m.version for m in plan(migrations, applied)]

        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))  # serialize runners
        conn.execute(CREATE_TABLE_SQL)
        pending = plan(migrations, _get_applied(conn))

        for m in pending:
            _apply(conn, m)
        if not pending:
            logger.info("Database is up to date")

        return [m.version for m in pending]


def status(
    settings: DatabaseSettings | None = None,
    directory: Path | str = DEFAULT_DIR,
) -> list[tuple[str, str]]:
    """Return (version, state); state is applied, pending, changed or missing."""
    settings = settings or get_database_settings()
    migrations = discover(directory)

    with psycopg.connect(settings.dsn, autocommit=True) as conn:
        applied = _get_applied(conn) if _table_exists(conn) else {}

    result = []
    for m in migrations:
        if m.version not in applied:
            state = "pending"
        elif applied[m.version] != m.checksum:
            state = "changed"
        else:
            state = "applied"
        result.append((m.version, state))

    known = {m.version for m in migrations}
    result.extend((v, "missing") for v in sorted(applied) if v not in known)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chowdeck database migrations")
    sub = parser.add_subparsers(dest="command", required=True)

    up = sub.add_parser("up", help="Apply pending migrations")
    up.add_argument("--dry-run", action="store_true", help="Show what would run")
    st = sub.add_parser("status", help="Show migration status")
    for cmd in (up, st):
        cmd.add_argument("--dir", default=str(DEFAULT_DIR), help="Migrations directory")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        if args.command == "up":
            versions = migrate(directory=args.dir, dry_run=args.dry_run)
            verb = "Would apply" if args.dry_run else "Applied"
            tail = f": {', '.join(versions)}" if versions else ""
            print(f"{verb} {len(versions)} migration(s){tail}")
        else:
            for version, state in status(directory=args.dir):
                print(f"{state:<8} {version}")
    except MigrationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())