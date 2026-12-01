import logging
from collections import deque
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request

from .api import ApiError, api_error_response, read_ingest
from .config import Settings
from .dns_lookup import DNSLookup
from .enrichment import Enricher
from .extraction import GeminiExtractor
from .pipeline import Pipeline, validated_input
from .safe_http import SafeHTTP
from .schemas import ErrorResponse, IngestRequest, IngestResponse
from .trace import StageTimer

logger = logging.getLogger(__name__)


async def unexpected_error_response(request: Request, error: Exception):
    # Avoid logging exception text, raw leads or provider request details.
    logger.error("Unhandled LeadOps request error: %s", type(error).__name__)
    return await api_error_response(request, ApiError(500, "internal_error", "An internal error occurred"))


def create_app(settings: Settings | None = None, *, provider_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = settings if settings is not None else Settings()
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, transport=provider_transport) as http:
            dns = DNSLookup(config.dns_timeout_seconds)
            app.state.settings = config
            app.state.pipeline = Pipeline(GeminiExtractor(config, http), Enricher(config, dns, SafeHTTP(dns)))
            # Development-only retention. Bounded and entirely lost on restart.
            app.state.recent_leads = deque(maxlen=100)
            yield

    app = FastAPI(title="LeadOps", version="0.1.0", lifespan=lifespan)
    app.add_exception_handler(ApiError, api_error_response)
    app.add_exception_handler(Exception, unexpected_error_response)

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/api/ingest", response_model=IngestResponse, status_code=201,
        responses={400: {"model": ErrorResponse}, 413: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
        openapi_extra={"requestBody": {"required": True, "content": {
            "application/json": {"schema": IngestRequest.model_json_schema()},
        }}},
    )
    async def ingest(request: Request) -> IngestResponse:
        timer = StageTimer("input_validation")
        lead = await read_ingest(request, request.app.state.settings)
        result = await request.app.state.pipeline.process(lead, validation=validated_input(timer, lead))
        request.app.state.recent_leads.append(result)
        return result.response

    return app


app = create_app()
