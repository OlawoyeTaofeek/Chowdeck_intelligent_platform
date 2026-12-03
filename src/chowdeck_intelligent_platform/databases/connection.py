"""Connection pool lifecycle (psycopg 3 ConnectionPool).

One pool per process, created lazily on first use and closed on exit.
Application code should not call this module directly for queries. Use ``session.py``.

    from connections import check_database, close_pool

    check_database()   # readiness probe: True / False
    close_pool()       # call from your shutdown hook (also registered with atexit)
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .database import DatabaseSettings, get_database_settings

logger = logging.getLogger(__name__)

_pool: AsyncConnectionPool | None = None
_lock = asyncio.Lock()


async def create_pool(settings: DatabaseSettings | None = None) -> AsyncConnectionPool:
    """Create, open, and warm up the connection pool."""
    settings = settings or get_database_settings()
    cfg = settings.pool

    pool = AsyncConnectionPool(
        conninfo=settings.dsn,
        min_size=cfg.min_size,
        max_size=cfg.max_size,
        timeout=cfg.timeout,
        max_lifetime=cfg.max_lifetime,
        max_idle=cfg.max_idle,
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "row_factory": dict_row},
        name="chowdeck",
        open=False,
    )

    try:
        await pool.open(wait=True, timeout=settings.connect_timeout)
    except Exception:
        await pool.close()
        logger.exception("Failed to initialize PostgreSQL connection pool")
        raise

    logger.info(
        "PostgreSQL pool ready: %s (min=%s, max=%s)",
        settings.safe_dsn, cfg.min_size, cfg.max_size,
    )
    return pool


async def get_pool() -> AsyncConnectionPool:
    """Return the shared pool, creating it once."""
    global _pool
    if _pool is None:
        async with _lock:
            if _pool is None:
                _pool = await create_pool()
    return _pool


async def close_pool() -> None:
    """Close the pool and release all connections."""
    global _pool
    async with _lock:
        pool, _pool = _pool, None
        if pool is not None:
            await pool.close()
            logger.info("PostgreSQL pool closed")


async def check_database(timeout: float = 5.0) -> bool:
    """Return True if PostgreSQL is reachable and answers a query."""
    try:
        pool = await get_pool()
        async with pool.connection(timeout=timeout) as conn:
            await conn.execute("SELECT 1")
        return True
    except (psycopg.Error, TimeoutError):
        logger.exception("PostgreSQL health check failed")
        return False


async def pool_stats() -> dict[str, Any]:
    """Return pool statistics for monitoring."""
    return (await get_pool()).get_stats()