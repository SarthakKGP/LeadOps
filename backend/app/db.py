import logging
from contextlib import asynccontextmanager
from math import ceil

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool, PoolClosed, PoolTimeout, TooManyRequests

from .config import Settings

logger = logging.getLogger(__name__)


class StorageUnavailable(Exception):
    pass


def connection_options(settings: Settings) -> tuple[str, dict]:
    url = settings.database_url.get_secret_value().strip() if settings.database_url else ""
    if not url:
        raise StorageUnavailable("DATABASE_URL is required")
    return url, {
        "sslmode": "verify-full",
        "gssencmode": "disable",
        "sslrootcert": settings.database_ssl_root_cert or "system",
        "connect_timeout": max(2, ceil(settings.database_timeout_seconds)),
        "row_factory": dict_row,
    }


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.pool: AsyncConnectionPool | None = None

    async def start(self) -> None:
        try:
            conninfo, kwargs = connection_options(self.settings)
            self.pool = AsyncConnectionPool(
                make_conninfo(conninfo), kwargs=kwargs, min_size=0, max_size=self.settings.database_pool_max,
                timeout=self.settings.database_timeout_seconds, max_waiting=64, configure=self._configure, open=False,
            )
            await self.pool.open()
        except (StorageUnavailable, psycopg.Error, ValueError):
            logger.warning("Database configuration unavailable. Check DATABASE_URL and TLS configuration.")

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()

    async def _configure(self, conn) -> None:
        # Keep the application schema separate from Supabase's exposed schemas.
        await conn.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(self.settings.database_schema)))
        await conn.execute("SET TIME ZONE 'UTC'")
        await conn.commit()

    @asynccontextmanager
    async def connection(self):
        if self.pool is None:
            raise StorageUnavailable("Database unavailable")
        try:
            async with self.pool.connection() as conn:
                yield conn
        except (psycopg.Error, PoolClosed, PoolTimeout, TooManyRequests):
            raise StorageUnavailable("Database unavailable") from None

    async def ready(self) -> bool:
        async with self.connection() as conn:
            row = await (await conn.execute(
                "SELECT 1 FROM schema_migrations WHERE version = %s AND to_regclass('leads') IS NOT NULL",
                ("002_webhook",),
            )).fetchone()
            return row is not None
