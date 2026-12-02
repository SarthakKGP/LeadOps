from uuid import UUID, uuid4

from psycopg.types.json import Jsonb


async def lock_destination(conn, schema: str) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (schema + ":webhook-destination",))


async def destination(conn) -> dict | None:
    return await (await conn.execute(
        "SELECT version, enabled, url, destination_origin FROM webhook_settings ORDER BY version DESC LIMIT 1",
    )).fetchone()


async def enqueue_delivery(conn, schema: str, lead_id: UUID, payload: dict) -> str:
    await lock_destination(conn, schema)
    active = await destination(conn)
    version = active["version"] if active and active["enabled"] else None
    state = "PENDING" if version else "NOT_CONFIGURED"
    await conn.execute(
        """INSERT INTO webhook_deliveries (lead_id, event_id, destination_version, payload, state)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT (lead_id) DO NOTHING""",
        (lead_id, uuid4(), version, Jsonb(payload), state),
    )
    return state
