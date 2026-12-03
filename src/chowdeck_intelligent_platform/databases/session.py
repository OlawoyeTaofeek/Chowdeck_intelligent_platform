"""Unit-of-work helpers on the asynchronous PostgreSQL pool.

The session layer provides the application's database access boundary.

Transactions:
    * A top-level transaction borrows one connection from the pool.
    * Successful blocks are committed.
    * Failed blocks are rolled back.
    * Nested transactions on the same task use PostgreSQL SAVEPOINTs.
    * Nested calls therefore do not consume additional pool connections.

Examples:

    async with transaction() as conn:
        await conn.execute(
            "UPDATE app.orders "
            "SET order_status = %s "
            "WHERE order_id = %s",
            ("accepted", 42),
        )

    rows = await fetch_all(
        "SELECT * FROM app.orders WHERE customer_id = %s",
        (7,),
    )

    order = await fetch_one(
        "SELECT * FROM app.orders WHERE order_id = %s",
        (42,),
    )

    affected = await execute(
        "UPDATE app.orders SET order_status = %s WHERE order_id = %s",
        ("accepted", 42),
    )
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

import psycopg
from psycopg import sql

from .connection import get_pool

Params = Sequence[Any] | Mapping[str, Any] | None
Query = str | sql.Composable

_active: ContextVar[psycopg.AsyncConnection[Any] | None] = ContextVar("active_connection", default=None)


@asynccontextmanager
async def transaction(*, read_only: bool = False) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
    """Run a block inside one database transaction.

    Top-level calls borrow one connection from the pool.

    Nested calls on the same async task reuse that connection and
    create a PostgreSQL SAVEPOINT instead of borrowing another
    connection.
    """
    if (existing := _active.get()) is not None:
        async with existing.transaction():
            yield existing
        return

    pool = await get_pool()
    async with pool.connection() as conn:
        token = _active.set(conn)
        try:
            async with conn.transaction():
                if read_only:
                    await conn.execute("SET TRANSACTION READ ONLY")
                yield conn
        finally:
            _active.reset(token)


async def fetch_all(query: Query, params: Params = None) -> list[dict[str, Any]]:
    """Execute a read query and return all rows as dictionaries."""
    async with transaction(read_only=True) as conn:
        return await (await conn.execute(query, params)).fetchall()


async def fetch_one(query: Query, params: Params = None) -> dict[str, Any] | None:
    """Execute a read query and return one row, or None."""
    async with transaction(read_only=True) as conn:
        return await (await conn.execute(query, params)).fetchone()


async def execute(query: Query, params: Params = None) -> int:
    """Execute one write statement inside its own transaction.

    Returns the number of affected rows.
    """
    async with transaction() as conn:
        return (await conn.execute(query, params)).rowcount


async def execute_many(query: Query, params_seq: Sequence[Params]) -> int:
    """Execute one statement for many parameter sets.

    All executions occur inside one transaction.

    Returns the number of affected rows reported by Psycopg.
    """
    async with transaction() as conn, conn.cursor() as cur:
        await cur.executemany(query, params_seq)
        return cur.rowcount