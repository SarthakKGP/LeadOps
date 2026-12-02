from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Source = Literal["email", "form", "dm", "transcript"]
Intent = Literal["SALES", "PARTNERSHIP", "SUPPORT", "SPAM", "UNKNOWN"]
Urgency = Literal["HIGH", "MEDIUM", "LOW"]
Status = Literal["AUTO_QUALIFIED", "NEEDS_REVIEW", "REJECTED"]
LeadStatus = Literal["AUTO_QUALIFIED", "NEEDS_REVIEW", "APPROVED", "REJECTED"]
NullableField = Literal["contact_name", "email", "company_name", "company_domain", "budget"]
NULLABLE_FIELDS: tuple[NullableField, ...] = (
    "contact_name", "email", "company_name", "company_domain", "budget"
)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class IngestRequest(StrictModel):
    source: Source
    raw_text: str
    external_id: Annotated[str, StringConstraints(max_length=128)] | None = None

    @field_validator("raw_text")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("raw_text must be a non-empty string")
        if "\x00" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise ValueError("raw_text must contain valid text")
        return value

    @field_validator("external_id")
    @classmethod
    def valid_external_id(cls, value: str | None) -> str | None:
        if value and ("\x00" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value)):
            raise ValueError("external_id must contain valid text")
        return value


class Extracted(StrictModel):
    contact_name: ShortText | None
    email: ShortText | None
    company_name: ShortText | None
    company_domain: ShortText | None
    intent: Intent
    urgency: Urgency
    budget: ShortText | None
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    confidence_score: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    missing_fields: list[NullableField]


class Enrichment(StrictModel):
    domain_valid: bool = False
    is_free_email: bool = False
    website_live: bool = False
    website_status_code: int | None = None
    website_title: str | None = None
    enrichment_errors: list[str] = Field(default_factory=list)


class IngestResponse(StrictModel):
    lead_id: UUID
    status: Status
    extracted: Extracted
    enrichment: Enrichment
    routing_reason: str


class ErrorDetail(StrictModel):
    code: str
    message: str
    field: str | None = None
    lead_id: UUID | None = None


class ErrorResponse(StrictModel):
    error: ErrorDetail
