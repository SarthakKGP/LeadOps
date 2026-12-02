import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import Field

from .api import ApiError
from .db import StorageUnavailable
from .outbox import destination, lock_destination
from .safe_http import SafeHTTP, SafeHTTPError, vetted_url
from .schemas import StrictModel
from .store import LeadStore
from .trace import StageTimer

logger = logging.getLogger(__name__)
RETRYABLE = {"NOT_CONFIGURED", "FAILED", "UNKNOWN", "DESTINATION_CHANGED"}


class DestinationRequest(StrictModel):
    url: str | None = Field(max_length=2048)


def public_settings(row: dict | None) -> dict:
    return {
        "enabled": bool(row and row["enabled"]),
        "destination_origin": row["destination_origin"] if row and row["enabled"] else None,
        "version": row["version"] if row else 0,
    }


@dataclass(frozen=True)
class Delivery:
    lead_id: UUID
    event_id: UUID
    claim_token: UUID
    url: str
    payload: dict
    attempt: dict


class Webhooks:
    def __init__(self, store: LeadStore, http: SafeHTTP) -> None:
        self.store = store
        self.http = http
        self.settings = store.settings
        self.wake = asyncio.Event()

    def _block_self(self, host: str) -> None:
        # The deploy configuration supplies the public application origin.
        origin = self.settings.public_app_origin
        if origin and urlsplit(origin).hostname == host:
            raise SafeHTTPError("SELF_DESTINATION", blocked=True)

    async def get_settings(self) -> dict:
        async with self.store.connection() as conn:
            return public_settings(await destination(conn))

    async def configure(self, raw_url: str | None) -> dict:
        url = origin = None
        if raw_url is not None:
            try:
                _, host, _ = vetted_url(raw_url)
                self._block_self(host)
                url = str(await self.http.validate_destination(raw_url, self.settings.dns_timeout_seconds))
            except SafeHTTPError as err:
                raise ApiError(422, "invalid_webhook_destination", "Destination must resolve to a public HTTP(S) URL",
                               "url") from None
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
        async with self.store.connection() as conn:
            await lock_destination(conn, self.settings.database_schema)
            previous = await destination(conn)
            if previous and previous["url"] == url:
                return public_settings(previous)
            version = (previous["version"] if previous else 0) + 1
            await conn.execute(
                "INSERT INTO webhook_settings (version, enabled, url, destination_origin) VALUES (%s,%s,%s,%s)",
                (version, url is not None, url, origin),
            )
            await conn.execute(
                """UPDATE webhook_deliveries SET state = 'DESTINATION_CHANGED'
                   WHERE state = 'PENDING' AND destination_version IS DISTINCT FROM %s""", (version,),
            )
        return public_settings({"version": version, "enabled": url is not None, "destination_origin": origin})

    async def retry(self, lead_id: UUID) -> dict:
        async with self.store.connection() as conn:
            await lock_destination(conn, self.settings.database_schema)
            row = await (await conn.execute(
                "SELECT state FROM webhook_deliveries WHERE lead_id = %s FOR UPDATE", (lead_id,),
            )).fetchone()
            if row is None:
                raise ApiError(404, "delivery_not_found", "No webhook delivery exists for this lead")
            if row["state"] != "PENDING":
                if row["state"] not in RETRYABLE:
                    raise ApiError(409, "retry_not_available", "This delivery is not eligible for retry")
                active = await destination(conn)
                if not active or not active["enabled"]:
                    raise ApiError(409, "webhook_not_configured", "Configure a destination before retrying")
                await conn.execute(
                    """UPDATE webhook_deliveries SET state = 'PENDING', destination_version = %s,
                       next_eligible_at = clock_timestamp() WHERE lead_id = %s""",
                    (active["version"], lead_id),
                )
        self.wake.set()
        return {"lead_id": lead_id, "webhook_status": "PENDING"}

    async def _replace_attempt(self, conn, lead_id: UUID, token: UUID, state: str, attempt: dict) -> bool:
        updated = await conn.execute(
            """UPDATE webhook_deliveries SET state = %s, claim_token = NULL, lease_until = NULL,
               attempts = jsonb_set(attempts, ARRAY[(jsonb_array_length(attempts)-1)::text], %s)
               WHERE lead_id = %s AND claim_token = %s AND state = 'IN_PROGRESS'""",
            (state, Jsonb(attempt), lead_id, token),
        )
        return updated.rowcount == 1

    async def claim(self) -> Delivery | None:
        async with self.store.connection() as conn:
            await lock_destination(conn, self.settings.database_schema)
            expired = await (await conn.execute(
                """SELECT lead_id, claim_token, attempts FROM webhook_deliveries
                   WHERE state = 'IN_PROGRESS' AND lease_until <= clock_timestamp()
                   ORDER BY lease_until LIMIT 1 FOR UPDATE SKIP LOCKED""",
            )).fetchone()
            if expired:
                attempt = expired["attempts"][-1] | {
                    "outcome": "UNKNOWN", "observed_at": datetime.now(UTC).isoformat(),
                    "error_code": "DELIVERY_INTERRUPTED",
                }
                await self._replace_attempt(conn, expired["lead_id"], expired["claim_token"], "UNKNOWN", attempt)

            active = await destination(conn)
            if not active or not active["enabled"]:
                return None
            row = await (await conn.execute(
                """SELECT lead_id, event_id, payload, attempts, clock_timestamp() AS claimed_at
                   FROM webhook_deliveries WHERE state = 'PENDING' AND destination_version = %s
                     AND next_eligible_at <= clock_timestamp() AND NOT EXISTS (
                       SELECT 1 FROM webhook_deliveries
                       WHERE attempt_started_at > clock_timestamp() - %s * interval '1 second'
                     )
                   ORDER BY next_eligible_at, lead_id LIMIT 1 FOR UPDATE SKIP LOCKED""",
                (active["version"], 60 / self.settings.webhook_requests_per_minute),
            )).fetchone()
            if row is None:
                return None
            token = uuid4()
            attempt = {
                "number": len(row["attempts"]) + 1, "outcome": "IN_PROGRESS",
                "destination_version": active["version"], "destination_origin": active["destination_origin"],
                "started_at": row["claimed_at"].isoformat(), "finished_at": None, "duration_ms": None,
                "http_status": None, "error_code": None,
            }
            await conn.execute(
                """UPDATE webhook_deliveries SET state = 'IN_PROGRESS', claim_token = %s,
                   lease_until = clock_timestamp() + %s * interval '1 second', attempt_started_at = %s,
                   attempts = attempts || %s WHERE lead_id = %s""",
                (token, self.settings.webhook_timeout_seconds + 20, row["claimed_at"],
                 Jsonb([attempt]), row["lead_id"]),
            )
            return Delivery(row["lead_id"], row["event_id"], token, active["url"], row["payload"], attempt)

    async def send(self, item: Delivery) -> None:
        timer = StageTimer("webhook_attempt")
        try:
            _, host, _ = vetted_url(item.url)
            self._block_self(host)
            result = await self.http.request(
                "POST", item.url, timeout=self.settings.webhook_timeout_seconds, max_bytes=0,
                content=json.dumps(item.payload, ensure_ascii=True).encode("ascii"),
                idempotency_key=str(item.event_id), read_body=False,
            )
        except SafeHTTPError as error:
            status = error.status
            outcome = "UNKNOWN" if status is None and error.code in {"TIMEOUT", "CONNECTION_ERROR"} else "FAILED"
            if status is not None and 200 <= status < 300:
                outcome = "DELIVERED"
            code = None if outcome == "DELIVERED" else error.code
        else:
            status = result.status
            outcome = "DELIVERED" if 200 <= status < 300 else "FAILED"
            code = None if outcome == "DELIVERED" else "WEBHOOK_HTTP_ERROR"
        event = timer.finish(outcome.lower(), attempt_number=item.attempt["number"], http_status=status, error_code=code)
        attempt = item.attempt | {
            "outcome": outcome, "http_status": status, "error_code": code,
            "finished_at": event.finished_at.isoformat(), "duration_ms": event.duration_ms,
        }
        async with self.store.connection() as conn:
            if await self._replace_attempt(conn, item.lead_id, item.claim_token, outcome, attempt):
                await self.store.append_trace(conn, item.lead_id, event)

    async def _run(self) -> None:
        while True:
            try:
                item = await self.claim()
                if item:
                    await self.send(item)
                    continue
            except StorageUnavailable:
                await asyncio.sleep(2)
                continue
            except Exception as error:
                logger.error("Webhook worker operation failed: %s", type(error).__name__)
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=0.5)
            except TimeoutError:
                pass
            self.wake.clear()

    @asynccontextmanager
    async def running(self):
        task = asyncio.create_task(self._run())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
