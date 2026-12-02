import csv
from dataclasses import dataclass
from io import StringIO

from .api import ApiError, validate_ingest
from .config import Settings
from .schemas import IngestRequest, Source
from .trace import StageTimer, TraceEvent

COUNTS = ("queued", "running", "processed", "duplicate", "failed")
HEADERS = {"source", "raw_text", "external_id"}
# The ingress cap bounds parser memory and lets a large, well-formed cell fail at row level.
csv.field_size_limit(max(csv.field_size_limit(), 524288))
EXPORT_COLUMNS = (
    "lead_id", "source", "external_id", "status", "routing_reason", "contact_name", "email",
    "company_name", "company_domain", "intent", "urgency", "budget", "summary",
    "confidence_score", "missing_fields", "webhook_status", "created_at", "finalized_at",
)


@dataclass(frozen=True)
class CsvRow:
    number: int
    lead: IngestRequest | None
    source: Source | None
    validation: TraceEvent
    error: str | None = None


def parse_csv(data: bytes, settings: Settings) -> list[CsvRow]:
    if len(data) > settings.max_csv_bytes:
        raise ApiError(413, "csv_too_large", "CSV exceeds the byte limit")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeError:
        raise ApiError(400, "invalid_csv_encoding", "CSV must use UTF-8") from None

    rows = []
    # The file is already byte-bounded. Keep large but structurally valid cells isolatable.
    reader = csv.reader(StringIO(content, newline=""), strict=True)
    try:
        headers = next(reader, [])
        if not {"source", "raw_text"} <= set(headers) <= HEADERS or len(headers) != len(set(headers)):
            raise ApiError(400, "invalid_csv_headers", "CSV needs unique source and raw_text headers, with optional external_id")
        for number, cells in enumerate(reader, start=2):
            if number - 1 > settings.max_csv_rows:
                raise ApiError(413, "too_many_csv_rows", "CSV exceeds the row limit")
            timer = StageTimer("input_validation")
            if len(headers) != len(cells):
                rows.append(CsvRow(number, None, None, timer.finish("failed", error_code="invalid_column_count"),
                                   "invalid_column_count"))
                continue
            data_by_field = dict(zip(headers, cells))
            source = data_by_field["source"]
            source = source if source in ("email", "form", "dm", "transcript") else None
            try:
                lead = validate_ingest(data_by_field, settings)
            except ApiError as error:
                code = error.detail.code
                rows.append(CsvRow(number, None, source, timer.finish("failed", error_code=code), code))
            else:
                rows.append(CsvRow(number, lead, source, timer.finish("passed", source=source, row=number)))
    except csv.Error:
        raise ApiError(400, "invalid_csv_structure", "CSV records cannot be parsed reliably") from None
    if not rows:
        raise ApiError(400, "empty_csv", "CSV must contain at least one data row")
    return rows


def spreadsheet_safe(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    significant = text.lstrip()
    prefix = text[: len(text) - len(significant)]
    if significant.startswith(("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")) or any(
        char in prefix for char in "\t\r\n"
    ):
        return "'" + text
    return text


def csv_line(values) -> str:
    output = StringIO(newline="")
    csv.writer(output).writerow(spreadsheet_safe(value) for value in values)
    return output.getvalue()
