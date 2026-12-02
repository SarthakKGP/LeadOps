import json
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .config import Settings
from .schemas import ErrorDetail, ErrorResponse, IngestRequest


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, field: str | None = None, *,
        lead_id: UUID | None = None, retry_after: int | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.detail = ErrorDetail(code=code, message=message, field=field, lead_id=lead_id)
        self.headers = {"Retry-After": str(retry_after)} if retry_after is not None else None


async def api_error_response(_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content=ErrorResponse(error=error.detail).model_dump(mode="json", exclude_none=True),
        headers=error.headers,
    )


def invalid_constant(_value: str) -> None:
    raise ValueError("Nonfinite JSON constant")


async def read_ingest(request: Request, settings: Settings) -> IngestRequest:
    return validate_ingest(await read_json(request, settings.max_json_bytes), settings)


async def read_json(request: Request, limit: int) -> object:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise ApiError(413, "payload_too_large", "JSON body exceeds the byte limit")
        body.extend(chunk)
    try:
        return json.loads(body.decode("utf-8"), parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise ApiError(400, "malformed_json", "Request body must be valid UTF-8 JSON") from None


def validate_ingest(payload: object, settings: Settings) -> IngestRequest:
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
    if lead.external_id and len(lead.external_id) > settings.max_external_id_chars:
        raise ApiError(413, "external_id_too_long", "external_id exceeds the character limit", "external_id")
    return lead


async def read_csv_upload(request: Request, max_bytes: int) -> bytes:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise ApiError(400, "invalid_upload", "Upload a CSV in the multipart file field")

    async def bounded_stream():
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > max_bytes + 8192:
                raise MultiPartException("upload_byte_limit")
            yield chunk

    try:
        parser = MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=0)
        form = await parser.parse()
    except MultiPartException as error:
        if error.message == "upload_byte_limit":
            raise ApiError(413, "csv_too_large", "CSV exceeds the byte limit") from None
        raise ApiError(400, "invalid_upload", "Upload a CSV in the multipart file field") from None
    except MultipartParseError:
        raise ApiError(400, "invalid_upload", "Malformed multipart upload") from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise ApiError(400, "invalid_upload", "Upload a CSV in the multipart file field")
        data = await upload.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ApiError(413, "csv_too_large", "CSV exceeds the byte limit")
        return data
    finally:
        await form.close()
