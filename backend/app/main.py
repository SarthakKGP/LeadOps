import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .api import ApiError, api_error_response, read_csv_upload, read_ingest, read_json
from .config import Settings
from .csv_io import parse_csv
from .db import StorageUnavailable
from .dns_lookup import DNSLookup
from .enrichment import Enricher
from .extraction import GeminiExtractor
from .pipeline import Pipeline, validated_input
from .public_api import PublicBoundary, PublicLimits
from .quota import ProviderQuota
from .review import Reviewer, ReviewRequest
from .safe_http import SafeHTTP
from .schemas import ErrorResponse, IngestRequest, IngestResponse, LeadStatus
from .store import LeadStore, QueueFull
from .trace import StageTimer
from .webhook import DestinationRequest, Webhooks
from .worker import Worker

logger = logging.getLogger(__name__)
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


async def unexpected_error_response(request: Request, error: Exception):
    # Avoid logging exception text, raw leads or provider request details.
    logger.error("Unhandled LeadOps request error: %s", type(error).__name__)
    return await api_error_response(request, ApiError(500, "internal_error", "An internal error occurred"))


async def storage_error_response(request: Request, _error: StorageUnavailable):
    return await api_error_response(request, ApiError(503, "database_unavailable", "Database is unavailable",
                                                      retry_after=3))


def create_app(
    settings: Settings | None = None, *, provider_transport: httpx.AsyncBaseTransport | None = None,
    store: LeadStore | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = settings if settings is not None else Settings()
        database = store if store is not None else LeadStore(config)
        await database.start()
        try:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, transport=provider_transport) as http:
                verification = asyncio.Semaphore(config.enrichment_concurrency)
                dns = DNSLookup(config.dns_timeout_seconds, verification)
                safe_http = SafeHTTP(dns, verification)
                app.state.settings = config
                app.state.public_limits = PublicLimits(config)
                app.state.store = database
                app.state.pipeline = Pipeline(
                    GeminiExtractor(config, http, ProviderQuota(database)),
                    Enricher(config, dns, safe_http),
                )
                app.state.reviewer = Reviewer(database, app.state.pipeline.enricher)
                worker = Worker(database, app.state.pipeline)
                app.state.worker = worker
                app.state.webhooks = Webhooks(database, safe_http)
                async with worker.running(), app.state.webhooks.running():
                    yield
        finally:
            await database.close()

    app = FastAPI(title="LeadOps", version="0.1.0", lifespan=lifespan)
    app.add_middleware(PublicBoundary)
    app.add_exception_handler(ApiError, api_error_response)
    app.add_exception_handler(StorageUnavailable, storage_error_response)
    app.add_exception_handler(Exception, unexpected_error_response)

    @app.get("/api/health")
    async def health(request: Request) -> dict[str, str]:
        if not await request.app.state.store.ready():
            raise StorageUnavailable()
        return {"status": "ok"}

    @app.post(
        "/api/ingest", response_model=IngestResponse, status_code=201,
        responses={200: {"model": IngestResponse}, 400: {"model": ErrorResponse}, 413: {"model": ErrorResponse},
                   429: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/json": {"schema": IngestRequest.model_json_schema()},
        }}},
    )
    async def ingest(request: Request, response: Response) -> IngestResponse:
        timer = StageTimer("input_validation")
        lead = await read_ingest(request, request.app.state.settings)
        try:
            lead_id, created = await request.app.state.store.submit(lead, validated_input(timer, lead))
        except QueueFull:
            raise ApiError(429, "queue_full", "The intake queue is full", retry_after=5) from None
        try:
            result = await request.app.state.worker.result(lead_id)
        except StorageUnavailable:
            raise ApiError(503, "database_unavailable", "Database is unavailable", lead_id=lead_id,
                           retry_after=3) from None
        if result is None:
            raise ApiError(503, "ingest_pending", "Lead is still processing", lead_id=lead_id, retry_after=3)
        response.status_code = 201 if created else 200
        return IngestResponse.model_validate_json(json.dumps(result))

    @app.post("/api/batches", status_code=202, openapi_extra={"requestBody": {"required": True, "content": {
        "multipart/form-data": {"schema": {"type": "object", "required": ["file"], "properties": {
            "file": {"type": "string", "format": "binary"},
        }}},
    }}})
    async def upload_batch(request: Request):
        config = request.app.state.settings
        rows = parse_csv(await read_csv_upload(request, config.max_csv_bytes), config)
        batch_id = await request.app.state.store.create_batch(rows)
        request.app.state.worker.wake.set()
        return {"batch_id": batch_id, "state": "queued", "total_rows": len(rows)}

    @app.get("/api/batches/{id}")
    async def get_batch(request: Request, id: UUID):
        batch = await request.app.state.store.batch(id)
        if batch is None:
            raise ApiError(404, "batch_not_found", "Batch was not found")
        return batch

    @app.get("/api/leads")
    async def get_leads(
        request: Request, status: LeadStatus | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25, offset: Annotated[int, Query(ge=0)] = 0,
    ):
        return await request.app.state.store.list_leads(status, limit, offset)

    @app.get("/api/leads/export.csv")
    async def export_leads(request: Request, status: LeadStatus | None = None):
        output = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
        try:
            await request.app.state.store.export_to(status, output)
            output.seek(0)
        except BaseException:
            output.close()
            raise

        def chunks():
            with output:
                while chunk := output.read(65536):
                    yield chunk

        return StreamingResponse(chunks(), media_type="text/csv", headers={
            "Content-Disposition": 'attachment; filename="leadops.csv"',
        })

    @app.get("/api/leads/stats")
    async def lead_stats(request: Request):
        return await request.app.state.store.counts()

    @app.post("/api/leads/{id}/review")
    async def review_lead(request: Request, id: UUID):
        try:
            review = ReviewRequest.model_validate(await read_json(request, 8192))
        except ValidationError as error:
            field = ".".join(str(part) for part in error.errors(include_input=False)[0]["loc"])
            raise ApiError(422, "invalid_review", "Invalid review fields", field or None) from None
        return await request.app.state.reviewer.apply(id, review)

    @app.get("/api/leads/{id}")
    async def get_lead(request: Request, id: UUID):
        lead = await request.app.state.store.detail(id)
        if lead is None:
            raise ApiError(404, "lead_not_found", "Lead was not found")
        return lead

    @app.get("/api/settings/webhook")
    async def get_webhook(request: Request):
        return await request.app.state.webhooks.get_settings()

    @app.put("/api/settings/webhook")
    async def configure_webhook(request: Request):
        try:
            setting = DestinationRequest.model_validate(await read_json(request, 8192))
        except ValidationError:
            raise ApiError(422, "invalid_webhook_destination", "Enter a public HTTP(S) URL or null", "url") from None
        return await request.app.state.webhooks.configure(setting.url)

    @app.post("/api/leads/{id}/webhook/retry", status_code=202)
    async def retry_webhook(request: Request, id: UUID):
        return await request.app.state.webhooks.retry(id)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE", "HEAD", "OPTIONS"],
                   include_in_schema=False)
    async def unknown_api():
        raise ApiError(404, "api_not_found", "API endpoint was not found")

    if (FRONTEND / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="frontend-assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path == "api":
            raise ApiError(404, "api_not_found", "API endpoint was not found")
        target = FRONTEND / ("sample-leads.csv" if path == "sample-leads.csv" else "index.html")
        if (Path(path).suffix and path != "sample-leads.csv") or not target.is_file():
            raise ApiError(404, "frontend_not_found", "Frontend resource was not found")
        return FileResponse(target, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
