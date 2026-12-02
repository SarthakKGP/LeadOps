from dataclasses import replace
from typing import Annotated, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints, ValidationError

from .api import ApiError
from .contact import normalize_email, normalize_host
from .enrichment import Enricher
from .outbox import enqueue_delivery
from .schemas import NULLABLE_FIELDS, Extracted, Intent, ShortText, StrictModel, Urgency
from .store import LeadStore
from .trace import StageTimer

Summary = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
ReviewReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
IDENTITY_FIELDS = {"contact_name", "company_name", "email", "company_domain"}


class ReviewEdits(StrictModel):
    contact_name: ShortText | None = None
    email: ShortText | None = None
    company_name: ShortText | None = None
    company_domain: ShortText | None = None
    budget: ShortText | None = None
    intent: Intent | None = None
    urgency: Urgency | None = None
    summary: Summary | None = None


class ReviewRequest(StrictModel):
    version: Annotated[int, Field(ge=1, le=2147483647)]
    action: Literal["approve", "reject", "save"]
    edits: ReviewEdits = Field(default_factory=ReviewEdits)
    reason: ReviewReason | None = None


def review_not_found() -> ApiError:
    return ApiError(404, "lead_not_found", "Lead was not found")


def review_conflict() -> ApiError:
    return ApiError(409, "review_conflict", "The lead changed or is no longer eligible for review")


def clean_text(value: str) -> bool:
    return all(char != "\x00" and not 0xD800 <= ord(char) <= 0xDFFF for char in value)


def validate_edits(current: dict, request: ReviewRequest) -> tuple[Extracted, list[str]]:
    edits = request.edits.model_dump(exclude_unset=True)
    for name, value in edits.items():
        if isinstance(value, str) and not clean_text(value):
            raise ApiError(422, "invalid_review", "Field must contain valid text", name)
        if name == "email" and value is not None:
            normalized = normalize_email(value)
            if normalized is None:
                raise ApiError(422, "invalid_review", "Enter a valid email address", name)
            edits[name] = normalized
        if name == "company_domain" and value is not None:
            normalized = normalize_host(value)
            if normalized is None:
                raise ApiError(422, "invalid_review", "Enter a hostname without a URL path", name)
            edits[name] = normalized
    updated = current | edits
    updated["missing_fields"] = [name for name in NULLABLE_FIELDS if updated[name] is None]
    changed = [name for name in edits if current[name] != updated[name]]
    if (request.action != "save" or IDENTITY_FIELDS.intersection(changed)) and not request.reason:
        raise ApiError(422, "review_reason_required", "Provide a reason for this review action", "reason")
    if request.reason and not clean_text(request.reason):
        raise ApiError(422, "invalid_review", "Reason must contain valid text", "reason")
    try:
        return Extracted.model_validate(updated), changed
    except ValidationError as error:
        field = str(error.errors(include_input=False)[0]["loc"][0])
        raise ApiError(422, "invalid_review", "Invalid extracted field", field) from None


class Reviewer:
    def __init__(self, store: LeadStore, enricher: Enricher) -> None:
        self.store = store
        self.enricher = enricher

    async def apply(self, lead_id: UUID, request: ReviewRequest) -> dict:
        timer = StageTimer("review")
        async with self.store.connection() as conn:
            current = await (await conn.execute(
                "SELECT status, version, extracted, enrichment, routing_reason FROM leads WHERE id = %s", (lead_id,),
            )).fetchone()
        if current is None:
            raise review_not_found()
        if current["version"] != request.version or current["status"] != "NEEDS_REVIEW":
            raise review_conflict()

        extracted, changed = validate_edits(current["extracted"], request)
        enrichment = current["enrichment"]
        evidence = ()
        if {"email", "company_domain"}.intersection(changed):
            result = await self.enricher.enrich(extracted)
            enrichment = result.value.model_dump(mode="json")
            evidence = result.events
        status = {"approve": "APPROVED", "reject": "REJECTED", "save": "NEEDS_REVIEW"}[request.action]
        routing_reason = request.reason if request.action != "save" else current["routing_reason"]
        version = request.version + 1
        edited = extracted.model_dump(mode="json")
        async with self.store.connection() as conn:
            changed_row = await conn.execute(
                """UPDATE leads SET version = %s, status = %s, routing_reason = %s, extracted = %s, enrichment = %s
                   WHERE id = %s AND version = %s AND status = 'NEEDS_REVIEW'""",
                (version, status, routing_reason, Jsonb(edited), Jsonb(enrichment), lead_id, request.version),
            )
            if not changed_row.rowcount:
                raise review_conflict()
            for event in evidence:
                await self.store.append_trace(
                    conn, lead_id, replace(event, details=event.details | {"review_version": version}),
                )
            await self.store.append_trace(conn, lead_id, timer.finish(
                request.action, actor="anonymous", reason=request.reason, prior_version=request.version, version=version,
                old_status=current["status"], status=status,
                changes={name: {"before": current["extracted"][name], "after": edited[name]} for name in changed},
            ))
            webhook_status = "NOT_APPLICABLE"
            if status == "APPROVED":
                webhook_status = await enqueue_delivery(conn, self.store.settings.database_schema, lead_id, {
                    "lead_id": str(lead_id), "status": status, "routing_reason": routing_reason,
                    "extracted": edited, "enrichment": enrichment,
                })
        return {"lead_id": lead_id, "status": status, "version": version, "webhook_status": webhook_status}
