import hashlib
import unicodedata
from dataclasses import dataclass
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .csv_io import COUNTS, CsvRow
from .db import Database
from .outbox import enqueue_delivery
from .pipeline import PipelineResult, unpack_extraction
from .schemas import IngestRequest
from .trace import StageTimer, TraceEvent


class QueueFull(Exception):
    pass


def fingerprint(raw_text: str) -> str:
    normalized = " ".join(unicodedata.normalize("NFC", raw_text).split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Claim:
    id: UUID
    token: UUID
    lead: IngestRequest
    interactive: bool
    age_seconds: float
    recovery_count: int
    checkpoint: dict | None


class LeadStore(Database):
    async def append_trace(self, conn, lead_id: UUID, event: TraceEvent, submission_id: UUID | None = None):
        await conn.execute(
            """INSERT INTO trace_events (lead_id, submission_id, stage, outcome, started_at, finished_at,
               duration_ms, details) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (lead_id, submission_id, event.stage, event.outcome, event.started_at, event.finished_at,
             event.duration_ms, Jsonb(event.details)),
        )

    async def _submit(self, conn, lead: IngestRequest, validation: TraceEvent, *, batch_id=None, row_number=None):
        timer = StageTimer("deduplication")
        digest = fingerprint(lead.raw_text)
        interactive = batch_id is None
        cursor = await conn.execute(
            """INSERT INTO leads (id, fingerprint, source, raw_text, external_id, interactive)
               SELECT %s,%s,%s,%s,%s,%s WHERE
               (SELECT count(*) FROM leads WHERE processing_state <> 'complete') < %s
               ON CONFLICT (fingerprint) DO NOTHING RETURNING id""",
            (uuid4(), digest, lead.source, lead.raw_text, lead.external_id, interactive, self.settings.max_pending_leads),
        )
        row = await cursor.fetchone()
        created = row is not None
        if not created:
            row = await (await conn.execute("SELECT id FROM leads WHERE fingerprint = %s", (digest,))).fetchone()
            if row is None:
                raise QueueFull()
            if interactive:
                await conn.execute(
                    "UPDATE leads SET interactive = true WHERE id = %s AND processing_state = 'queued' AND NOT interactive",
                    (row["id"],),
                )
        lead_id = row["id"]
        submission_id = uuid4()
        await conn.execute(
            """INSERT INTO submissions (id,lead_id,batch_id,row_number,source,external_id,raw_text,state)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (submission_id, lead_id, batch_id, row_number, lead.source, lead.external_id, lead.raw_text,
             "queued" if created else "duplicate"),
        )
        await self.append_trace(conn, lead_id, validation, submission_id)
        await self.append_trace(conn, lead_id, timer.finish(
            "created" if created else "duplicate", source=lead.source, channel="csv" if batch_id else "ingest",
        ), submission_id)
        return lead_id, created

    async def submit(self, lead: IngestRequest, validation: TraceEvent):
        async with self.connection() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.settings.database_schema + ":admission",))
            return await self._submit(conn, lead, validation)

    async def create_batch(self, rows: list[CsvRow]) -> UUID:
        batch_id = uuid4()
        async with self.connection() as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.settings.database_schema + ":admission",))
            await conn.execute("INSERT INTO batches (id, total_rows) VALUES (%s,%s)", (batch_id, len(rows)))
            for row in rows:
                error = row.error
                if row.lead is not None:
                    try:
                        await self._submit(conn, row.lead, row.validation, batch_id=batch_id, row_number=row.number)
                        continue
                    except QueueFull:
                        error = "queue_full"
                await conn.execute(
                    """INSERT INTO submissions (id,batch_id,row_number,source,state,error_code)
                       VALUES (%s,%s,%s,%s,'failed',%s)""",
                    (uuid4(), batch_id, row.number, row.source, error),
                )
            await self._finish_batches(conn, [batch_id])
        return batch_id

    async def _finish_batches(self, conn, batch_ids: list[UUID]) -> None:
        if batch_ids:
            await conn.execute("SELECT id FROM batches WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (batch_ids,))
            await conn.execute(
                """UPDATE batches b SET finished_at = clock_timestamp()
                   WHERE b.id = ANY(%s) AND b.finished_at IS NULL AND NOT EXISTS (
                       SELECT 1 FROM submissions s JOIN leads l ON l.id = s.lead_id
                       WHERE s.batch_id = b.id AND l.processing_state <> 'complete'
                   )""", (batch_ids,),
            )

    async def claim(self, prefer_interactive: bool) -> Claim | None:
        token = uuid4()
        async with self.connection() as conn:
            row = await (await conn.execute(
                """WITH candidate AS (
                    SELECT id FROM leads
                    WHERE (processing_state = 'queued' AND next_eligible_at <= clock_timestamp())
                       OR (processing_state = 'running' AND lease_until <= clock_timestamp())
                    ORDER BY (interactive = %s) DESC, created_at, id FOR UPDATE SKIP LOCKED LIMIT 1
                ) UPDATE leads l SET processing_state = 'running', claim_token = %s,
                    lease_until = clock_timestamp() + %s * interval '1 second',
                    recovery_count = recovery_count + (l.processing_state = 'running')::int
                  FROM candidate WHERE l.id = candidate.id
                  RETURNING l.*, extract(epoch FROM clock_timestamp() - l.created_at) AS age_seconds""",
                (prefer_interactive, token, self.settings.job_lease_seconds),
            )).fetchone()
            if row is None:
                return None
            await conn.execute(
                "UPDATE submissions SET state = 'running' WHERE lead_id = %s AND state = 'queued'", (row["id"],),
            )
            if row["recovery_count"]:
                await self.append_trace(conn, row["id"], StageTimer("recovery").finish(
                    "claimed", recovery_count=row["recovery_count"], checkpoint_available=row["checkpoint"] is not None,
                ))
            return Claim(row["id"], token, IngestRequest(
                source=row["source"], raw_text=row["raw_text"], external_id=row["external_id"],
            ), row["interactive"], float(row["age_seconds"]), row["recovery_count"], row["checkpoint"])

    async def checkpoint(self, claim: Claim, payload: dict) -> bool:
        async with self.connection() as conn:
            cursor = await conn.execute(
                """UPDATE leads SET checkpoint = %s WHERE id = %s AND claim_token = %s AND checkpoint IS NULL
                   AND lease_until > clock_timestamp()""", (Jsonb(payload), claim.id, claim.token),
            )
            if cursor.rowcount:
                extraction, event = unpack_extraction(payload)
                for attempt in extraction.attempts:
                    await self.append_trace(conn, claim.id, attempt)
                await self.append_trace(conn, claim.id, event)
                if extraction.grounding_event:
                    await self.append_trace(conn, claim.id, extraction.grounding_event)
            return cursor.rowcount == 1

    async def defer(self, claim: Claim, seconds: float, code: str) -> None:
        async with self.connection() as conn:
            cursor = await conn.execute(
                """UPDATE leads SET processing_state = 'queued', claim_token = NULL, lease_until = NULL,
                   next_eligible_at = clock_timestamp() + %s * interval '1 second'
                   WHERE id = %s AND claim_token = %s AND lease_until > clock_timestamp()""",
                (seconds, claim.id, claim.token),
            )
            if cursor.rowcount:
                await conn.execute(
                    "UPDATE submissions SET state = 'queued', error_code = %s WHERE lead_id = %s AND state = 'running'",
                    (code, claim.id),
                )
                await self.append_trace(conn, claim.id, StageTimer("provider_quota").finish(
                    "deferred", error_code=code, retry_in_seconds=round(seconds, 3),
                ))

    async def finish(self, claim: Claim, result: PipelineResult, error: str | None = None) -> bool:
        payload = result.response.model_dump(mode="json")
        async with self.connection() as conn:
            row = await (await conn.execute(
                """WITH active_claim AS (
                      SELECT id, checkpoint IS NOT NULL AS has_checkpoint FROM leads
                        WHERE id = %s AND claim_token = %s AND lease_until > clock_timestamp() FOR UPDATE
                   )
                   UPDATE leads l SET processing_state = 'complete', claim_token = NULL, lease_until = NULL,
                   finalized_at = clock_timestamp(), status = %s, routing_reason = %s,
                   initial = %s, extracted = %s, enrichment = %s, checkpoint = NULL
                   FROM active_claim WHERE l.id = active_claim.id AND lease_until > clock_timestamp()
                   RETURNING active_claim.has_checkpoint""",
                (claim.id, claim.token, payload["status"], payload["routing_reason"],
                 Jsonb(payload), Jsonb(payload["extracted"]), Jsonb(payload["enrichment"])),
            )).fetchone()
            if row is None:
                return False
            for event in result.trace:
                if event.stage == "input_validation":
                    continue
                if row["has_checkpoint"] and error is None and (
                    event.stage in {"gemini_attempt", "extraction"}
                    or (event.stage == "schema_and_grounding" and event.outcome == "passed")
                ):
                    continue
                await self.append_trace(conn, claim.id, event)
            if payload["status"] == "AUTO_QUALIFIED":
                await enqueue_delivery(conn, self.settings.database_schema, claim.id, payload)
            await conn.execute(
                "UPDATE submissions SET state = %s, error_code = %s WHERE lead_id = %s AND state = 'running'",
                ("failed" if error else "processed", error, claim.id),
            )
            batch_rows = await (await conn.execute(
                "SELECT DISTINCT batch_id FROM submissions WHERE lead_id = %s AND batch_id IS NOT NULL", (claim.id,),
            )).fetchall()
            await self._finish_batches(conn, [row["batch_id"] for row in batch_rows])
            return True

    async def result(self, lead_id: UUID) -> dict | None:
        async with self.connection() as conn:
            row = await (await conn.execute("SELECT initial FROM leads WHERE id = %s", (lead_id,))).fetchone()
            return row["initial"] if row else None

    async def batch(self, batch_id: UUID) -> dict | None:
        async with self.connection() as conn:
            batch = await (await conn.execute("SELECT * FROM batches WHERE id = %s FOR SHARE", (batch_id,))).fetchone()
            if batch is None:
                return None
            rows = await (await conn.execute(
                """SELECT s.row_number AS row, s.state, s.lead_id, s.error_code, l.processing_state AS lead_state
                   FROM submissions s LEFT JOIN leads l ON l.id = s.lead_id
                   WHERE s.batch_id = %s ORDER BY s.row_number""", (batch_id,),
            )).fetchall()
            counts = dict.fromkeys(COUNTS, 0)
            for row in rows:
                counts[row["state"]] += 1
            pending = counts["queued"] + counts["running"]
            complete = not pending and not any(
                row["state"] == "duplicate" and row["lead_state"] != "complete" for row in rows
            )
            state = "complete" if complete else "queued" if counts["queued"] == len(rows) else "running"
            return {"batch_id": batch_id, "state": state, "total_rows": batch["total_rows"], "counts": counts, "rows": rows}

    async def list_leads(self, status: str | None, limit: int, offset: int) -> dict:
        predicate = "finalized_at IS NOT NULL AND (%s::text IS NULL OR status = %s)"
        async with self.connection() as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            total = await (await conn.execute(
                f"SELECT count(*) AS total FROM leads WHERE {predicate}", (status, status),
            )).fetchone()
            items = await (await conn.execute(
                f"""SELECT id AS lead_id, status, source, version, created_at, finalized_at,
                       extracted ->> 'contact_name' AS contact_name, extracted ->> 'company_name' AS company_name,
                       extracted ->> 'intent' AS intent, (extracted ->> 'confidence_score')::double precision AS confidence_score,
                       (initial -> 'extracted' ->> 'summary' = 'No validated extraction is available.') AS fallback_confidence,
                       COALESCE(d.state, 'NOT_APPLICABLE') AS webhook_status
                    FROM leads l LEFT JOIN webhook_deliveries d ON d.lead_id = l.id
                    WHERE {predicate} ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s""",
                (status, status, limit, offset),
            )).fetchall()
        return {"items": items, "total": total["total"]}

    async def counts(self) -> dict:
        counts = dict.fromkeys(("AUTO_QUALIFIED", "NEEDS_REVIEW", "APPROVED", "REJECTED"), 0)
        async with self.connection() as conn:
            rows = await (await conn.execute(
                "SELECT status, count(*) AS count FROM leads WHERE finalized_at IS NOT NULL GROUP BY status",
            )).fetchall()
        counts.update({row["status"]: row["count"] for row in rows})
        return {"total": sum(counts.values()), "counts": counts}

    async def detail(self, lead_id: UUID) -> dict | None:
        async with self.connection() as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result = await (await conn.execute(
                """SELECT id AS lead_id, version, status, routing_reason, source, raw_text, external_id,
                          created_at, finalized_at, processing_state, initial, extracted, enrichment
                   FROM leads WHERE id = %s""", (lead_id,),
            )).fetchone()
            if result is None:
                return None
            result["submissions"] = await (await conn.execute(
                """SELECT id, batch_id, row_number, source, external_id, raw_text, state, error_code, received_at
                   FROM submissions WHERE lead_id = %s ORDER BY received_at, id""", (lead_id,),
            )).fetchall()
            result["trace"] = await (await conn.execute(
                """SELECT id, submission_id, stage, outcome, started_at, finished_at, duration_ms, details
                   FROM trace_events WHERE lead_id = %s ORDER BY id""", (lead_id,),
            )).fetchall()
            result["reviews"] = [event for event in result["trace"] if event["stage"] == "review"]
            result["delivery"] = await (await conn.execute(
                "SELECT state, event_id, attempts FROM webhook_deliveries WHERE lead_id = %s", (lead_id,),
            )).fetchone() or {"state": "NOT_APPLICABLE", "event_id": None, "attempts": []}
            return result

    async def export_to(self, status: str | None, output) -> None:
        from .csv_io import EXPORT_COLUMNS, csv_line

        output.write(csv_line(EXPORT_COLUMNS).encode("utf-8"))
        async with self.connection() as conn, conn.cursor(name="leadops_export") as cursor:
            await cursor.execute(
                """SELECT l.id AS lead_id, l.source, l.external_id, l.status, l.routing_reason,
                          l.extracted, l.created_at, l.finalized_at, COALESCE(d.state, 'NOT_APPLICABLE') AS webhook_status
                   FROM leads l LEFT JOIN webhook_deliveries d ON d.lead_id = l.id
                   WHERE l.finalized_at IS NOT NULL AND (%s::text IS NULL OR l.status = %s)
                   ORDER BY l.created_at DESC, l.id DESC""", (status, status),
            )
            async for row in cursor:
                values = row | (row["extracted"] or {})
                values["missing_fields"] = ", ".join(values.get("missing_fields", []))
                output.write(csv_line(values.get(name) for name in EXPORT_COLUMNS).encode("utf-8"))
