import asyncio

import pytest
from uvicorn import Config

from backend.app.config import Settings
from backend.app.db import Database, StorageUnavailable, connection_options
from backend.app.migrate import migrate
from backend.app.runtime import run_database
from backend.tests.postgres_support import isolated_postgres


def test_missing_database_fails_closed():
    async def run():
        db = Database(Settings(_env_file=None, database_url=None))
        await db.start()
        with pytest.raises(StorageUnavailable):
            await db.ready()
        await db.close()
    run_database(run())


def test_runtime_overrides_insecure_tls_in_connection_string():
    settings = Settings(_env_file=None, database_url="postgresql://localhost/db?sslmode=disable")
    _, options = connection_options(settings)
    assert options["sslmode"] == "verify-full"


def test_uvicorn_custom_loop_factory_returns_a_running_loop():
    config = Config("backend.app.main:app", loop="backend.app.runtime:uvicorn_loop")

    async def current_loop():
        return asyncio.get_running_loop()

    with asyncio.Runner(loop_factory=config.get_loop_factory()) as runner:
        assert runner.run(current_loop()) is runner.get_loop()


def test_versioned_migration_is_repeatable_and_connection_uses_tls():
    async def run():
        async with isolated_postgres() as settings:
            assert await migrate(settings) == []
            db = Database(settings)
            await db.start()
            try:
                assert await db.ready()
                async with db.connection() as conn:
                    row = await (await conn.execute(
                        "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()",
                    )).fetchone()
                    assert row["ssl"] is True
                    assert (await (await conn.execute("SHOW TIME ZONE")).fetchone())["TimeZone"] == "UTC"
                    tables = await (await conn.execute(
                        "SELECT tablename FROM pg_tables WHERE schemaname = %s", (settings.database_schema,),
                    )).fetchall()
                    assert {r["tablename"] for r in tables} == {
                        "schema_migrations", "leads", "submissions", "batches", "trace_events",
                        "webhook_settings", "webhook_deliveries", "provider_usage",
                    }
            finally:
                await db.close()
    run_database(run())
