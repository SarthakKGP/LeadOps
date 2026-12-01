import json

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .config import Settings
from .schemas import ErrorDetail, ErrorResponse, IngestRequest


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.detail = ErrorDetail(code=code, message=message, field=field)


async def api_error_response(_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content=ErrorResponse(error=error.detail).model_dump(exclude_none=True),
    )


def invalid_constant(_value: str) -> None:
    raise ValueError("Nonfinite JSON constant")


async def read_ingest(request: Request, settings: Settings) -> IngestRequest:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > settings.max_json_bytes:
            raise ApiError(413, "payload_too_large", "JSON body exceeds the byte limit")
        body.extend(chunk)
    try:
        payload = json.loads(body.decode("utf-8"), parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise ApiError(400, "malformed_json", "Request body must be valid UTF-8 JSON") from None
    if not isinstance(payload, dict):
        raise ApiError(400, "invalid_body", "Request body must be a JSON object")
    try:
        lead = IngestRequest.model_validate(payload)
    except ValidationError as error:
        fields = {item["loc"][0] for item in error.errors(include_input=False)}
        if "raw_text" in fields:
            raw_text = payload.get("raw_text")
            message = "raw_text must be a non-empty string"
            if isinstance(raw_text, str) and raw_text.strip():
                message = "raw_text must contain valid text"
            raise ApiError(400, "invalid_raw_text", message, "raw_text") from None
        if "source" in fields:
            raise ApiError(400, "invalid_source", "source must be email, form, dm or transcript", "source") from None
        raise ApiError(400, "invalid_body", "Unexpected fields or invalid external_id") from None
    if len(lead.raw_text) > settings.max_raw_text_chars:
        raise ApiError(413, "raw_text_too_long", "raw_text exceeds the character limit", "raw_text")
    return lead
