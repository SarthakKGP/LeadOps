import asyncio
import json
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest

from backend.app.config import Settings
from backend.app.dns_lookup import DNSResult
from backend.app.enrichment import Enricher
from backend.app.main import create_app
from backend.app.safe_http import SafeResponse
from backend.app.schemas import NULLABLE_FIELDS
from backend.tests.fake_store import FixtureStore
from backend.tests.test_enrichment import FixtureDNS, FixtureWebsite
from backend.tests.test_extraction import RAW, VALID, provider_output

RESPONSE_FIELDS = {"lead_id", "status", "extracted", "enrichment", "routing_reason"}
EXTRACTED_FIELDS = set(VALID) - {"intent_evidence", "non_actionable_evidence"}
ENRICHMENT_FIELDS = {
    "domain_valid", "is_free_email", "website_live", "website_status_code", "website_title", "enrichment_errors",
}


@asynccontextmanager
async def client_for(app):
    async with app.router.lifespan_context(app):
        if isinstance(app.state.store, FixtureStore):
            app.state.pipeline.extractor.quota = None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client


def dev_app(**overrides):
    settings = Settings(_env_file=None, **({"gemini_api_key": None} | overrides))
    return create_app(settings, store=FixtureStore(settings))


def test_health_and_swagger():
    async def run():
        async with client_for(dev_app()) as client:
            assert (await client.get("/api/health")).json() == {"status": "ok"}
            assert (await client.get("/docs")).status_code == 200
            paths = (await client.get("/openapi.json")).json()["paths"]
            ingest = paths["/api/ingest"]["post"]
            assert "/api/health" in paths
            assert ingest["requestBody"]["content"]["application/json"]["schema"]["required"] == ["source", "raw_text"]
            assert "400" in ingest["responses"]
            assert "422" not in ingest["responses"]
    asyncio.run(run())


@pytest.mark.parametrize(("payload", "code", "field"), [
    ({"source": "email"}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": ""}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": " \n\t "}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": None}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": 12}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": True}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": ["text"]}, "invalid_raw_text", "raw_text"),
    ({"source": "email", "raw_text": {"text": "text"}}, "invalid_raw_text", "raw_text"),
    ({"source": "EMAIL", "raw_text": RAW}, "invalid_source", "source"),
    ({"raw_text": RAW}, "invalid_source", "source"),
    ({"source": "dm", "raw_text": RAW, "external_id": 123}, "invalid_body", None),
    ({"source": "dm", "raw_text": RAW, "external_id": "\x00"}, "invalid_body", None),
    ({"source": "dm", "raw_text": "\ud800"}, "invalid_raw_text", "raw_text"),
    ([], "invalid_body", None),
])
def test_bad_ingest_returns_a_clear_400(payload, code, field):
    async def run():
        app = dev_app()
        async with client_for(app) as client:
            response = await client.post("/api/ingest", content=json.dumps(payload))
            assert response.status_code == 400
            error = response.json()["error"]
            assert error["code"] == code
            assert error.get("field") == field
            assert error["message"]
            assert not app.state.store.records
    asyncio.run(run())


@pytest.mark.parametrize("body", [
    b'{"source":"email","raw_text":', b'{"source":"email","raw_text":NaN}', b"\xff",
])
def test_malformed_json_returns_a_clear_400(body):
    async def run():
        async with client_for(dev_app()) as client:
            response = await client.post("/api/ingest", content=body)
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "malformed_json"
    asyncio.run(run())


def test_limits_reject_size_and_raw_text_before_processing():
    async def run():
        async with client_for(dev_app(max_json_bytes=100, max_raw_text_chars=10)) as client:
            too_big = await client.post("/api/ingest", content=b"x" * 101)
            too_long = await client.post("/api/ingest", json={"source": "form", "raw_text": "a" * 11})
            assert too_big.status_code == too_long.status_code == 413
            assert too_big.json()["error"]["code"] == "payload_too_large"
            assert too_long.json()["error"]["code"] == "raw_text_too_long"
    asyncio.run(run())


@pytest.mark.parametrize("source", ["email", "form", "dm", "transcript"])
def test_fallback_keeps_the_same_contract_and_preserves_original_input(source):
    async def run():
        app = dev_app()
        raw = f"  {RAW}\n"
        async with client_for(app) as client:
            response = await client.post("/api/ingest", json={"source": source, "raw_text": raw, "external_id": "fixture"})
            assert response.status_code == 201
            data = response.json()
            assert set(data) == RESPONSE_FIELDS
            assert set(data["extracted"]) == EXTRACTED_FIELDS
            assert set(data["enrichment"]) == ENRICHMENT_FIELDS
            assert UUID(data["lead_id"])
            assert data["status"] == "NEEDS_REVIEW"
            assert data["extracted"]["missing_fields"] == list(NULLABLE_FIELDS)
            assert data["extracted"]["confidence_score"] == 0.0
            result = app.state.store.records[-1]
            assert result.original.raw_text == raw
            assert result.original.external_id == "fixture"
            events = {event.stage: event for event in result.trace}
            assert events["extraction"].details["confidence_source"] == "fallback_sentinel"
            assert events["extraction"].details["error_code"] == "GEMINI_KEY_MISSING"
            assert events["enrichment"].outcome == "skipped"
            assert events["routing"].details["predicates"]["confidence_at_least_0_75"] is None
    asyncio.run(run())


def test_valid_ingest_runs_all_pipeline_stages_and_qualifies():
    async def run():
        settings = Settings(_env_file=None, gemini_api_key="fixture-key")
        app = create_app(settings, provider_transport=httpx.MockTransport(lambda _: provider_output(VALID)),
                         store=FixtureStore(settings))
        dns = FixtureDNS({
            ("example.org", "MX"): DNSResult("ok", ("10 mx.example.org.",)),
            ("mx.example.org.", "A"): DNSResult("ok", ("93.184.216.34",)),
        })
        website = FixtureWebsite(SafeResponse(200, "text/html", b"<title>Acme</title>"))
        async with client_for(app) as client:
            app.state.pipeline.enricher = Enricher(settings, dns, website)
            response = await client.post("/api/ingest", json={"source": "email", "raw_text": RAW})
            assert response.status_code == 201
            data = response.json()
            assert set(data) == RESPONSE_FIELDS
            assert data["status"] == "AUTO_QUALIFIED"
            assert data["enrichment"]["website_title"] == "Acme"
            assert data["extracted"]["email"] == "Mira@example.org"
            assert set(data["extracted"]) == EXTRACTED_FIELDS
            assert set(data["enrichment"]) == ENRICHMENT_FIELDS
            record = app.state.store.records[-1]
            assert record.original.raw_text == RAW
            assert [event.stage for event in record.trace] == [
                "input_validation", "gemini_attempt", "extraction", "schema_and_grounding",
                "email_verification", "website_verification", "enrichment", "routing", "response",
            ]
            assert all(event.started_at <= event.finished_at and event.duration_ms >= 0 for event in record.trace)
    asyncio.run(run())


def test_gibberish_is_rejected_without_provider_or_dns():
    async def run():
        def no_provider(_request):
            pytest.fail("gibberish must not call Gemini")

        settings = Settings(_env_file=None, gemini_api_key="fixture-key")
        app = create_app(settings, provider_transport=httpx.MockTransport(no_provider), store=FixtureStore(settings))
        async with client_for(app) as client:
            response = await client.post("/api/ingest", json={"source": "form", "raw_text": "?!.. !"})
            assert response.status_code == 201
            assert response.json()["status"] == "REJECTED"
            assert set(response.json()["extracted"]) == EXTRACTED_FIELDS
    asyncio.run(run())
