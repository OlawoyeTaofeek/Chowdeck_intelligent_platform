"""Shared pytest fixtures.

Integration tests talk to the local PostgreSQL from docker-compose (settings come
from .env). If the database is not reachable they are skipped, not failed, so
unit tests still run anywhere (e.g. CI without Docker).

Every integration test runs inside a transaction that is rolled back afterwards:
tests never leave rows behind in your development database.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from chowdeck_intelligent_platform.databases.database import get_database_settings


@pytest.fixture(scope="session")
def db_dsn() -> str:
    settings = get_database_settings()
    try:
        with psycopg.connect(settings.dsn, connect_timeout=3):
            pass
    except psycopg.OperationalError as exc:
        pytest.skip(
            f"PostgreSQL not reachable at {settings.safe_dsn} ({exc.__class__.__name__}). "
            "Run `make up` to start it."
        )
    return settings.dsn


@pytest.fixture()
def db(db_dsn: str) -> Iterator[psycopg.Connection]:
    """A connection inside a transaction that is always rolled back."""
    with psycopg.connect(db_dsn) as conn:
        try:
            yield conn
        finally:
            conn.rollback()
