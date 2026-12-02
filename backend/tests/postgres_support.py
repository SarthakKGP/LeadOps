import os
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from backend.app.config import Settings
from backend.app.db import connection_options
from backend.app.migrate import migrate


@asynccontextmanager
async def isolated_postgres(**overrides):
    # Explicitly opt into an integration database. DATABASE_URL is never used by tests.
    url = os.environ.get("LEADOPS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set LEADOPS_TEST_DATABASE_URL to run isolated PostgreSQL integration tests")
    settings = Settings(
        _env_file=None, database_url=url, database_ssl_root_cert=os.environ.get("LEADOPS_TEST_DATABASE_SSL_ROOT_CERT"),
        database_schema="leadops_test" + uuid4().hex, gemini_api_key=None, **overrides,
    )
    await migrate(settings)
    try:
        yield settings
    finally:
        conninfo, options = connection_options(settings)
        async with await psycopg.AsyncConnection.connect(conninfo, **options) as conn:
            await conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(settings.database_schema)))
