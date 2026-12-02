from pathlib import Path

from psycopg import AsyncConnection, Error, sql

from .config import Settings
from .db import StorageUnavailable, connection_options
from .runtime import run_database

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


async def migrate(settings: Settings) -> list[str]:
    url, options = connection_options(settings)
    applied = []
    async with await AsyncConnection.connect(url, **options) as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("leadops-migrate:" + settings.database_schema,))
        schema = sql.Identifier(settings.database_schema)
        await conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
        await conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(schema))
        await conn.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
        await conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
        for path in sorted(MIGRATIONS.glob("[0-9]*.sql")):
            cursor = await conn.execute("SELECT 1 FROM schema_migrations WHERE version = %s", (path.stem,))
            if await cursor.fetchone():
                continue
            await conn.execute(path.read_text(encoding="utf-8"))
            await conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            applied.append(path.stem)
    return applied


if __name__ == "__main__":
    try:
        versions = run_database(migrate(Settings()))
    except (StorageUnavailable, Error, ValueError, OSError):
        raise SystemExit("Migration failed. Check DATABASE_URL, DATABASE_SSL_ROOT_CERT and schema privileges.") from None
    print("Applied migrations: " + (", ".join(versions) if versions else "already current"))
