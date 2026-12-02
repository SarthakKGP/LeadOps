import asyncio
import json
from uuid import UUID

import httpx
from pydantic import SecretStr

from backend.app.dns_lookup import DNSResult
from backend.app.enrichment import Enricher
from backend.app.main import create_app
from backend.app.review import Reviewer, ReviewRequest
from backend.app.runtime import run_database
from backend.app.safe_http import SafeHTTP, SafeHTTPError, SafeResponse, vetted_url
from backend.app.store import LeadStore
from backend.app.webhook import Webhooks
from backend.tests.postgres_support import isolated_postgres
from backend.tests.test_app import client_for
from backend.tests.test_enrichment import FixtureDNS, FixtureWebsite
from backend.tests.test_extraction import RAW, VALID, provider_output
from backend.tests.test_phase2 import request_until

SECRET_URL = "https://example.org/private-fixture/path?token=fixture-token"


class WebhookFixture:
    """Explicit HTTP fixture. The API, worker, audit and database are real."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    async def validate_destination(self, url, _timeout):
        return vetted_url(url)[0]

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return SafeResponse(response, "", b"")


async def ingest_pending(client, text="Synthetic review inquiry"):
    result = await client.post("/api/ingest", json={"source": "form", "raw_text": text})
    assert result.status_code == 201
    assert result.json()["status"] == "NEEDS_REVIEW"
    return result.json()


async def review(client, ident, **data):
    return await client.post("/api/leads/" + ident + "/review", json=data)


def test_review_corrections_validate_and_preserve_initial_response_at_restart():
    async def run():
        async with isolated_postgres() as settings:
            app = create_app(settings)
            dns = FixtureDNS({("example.org", "MX"): DNSResult("ok", ("10 mx.example.org.",)),
                              ("mx.example.org.", "A"): DNSResult("ok", ("93.184.216.34",))})
            website = FixtureWebsite(SafeResponse(200, "text/html", b"<title>Example</title>"))
            async with client_for(app) as client:
                app.state.reviewer.enricher = Enricher(settings, dns, website)
                original = await ingest_pending(client)
                ident = original["lead_id"]
                for edits in ({"email": "broken"}, {"intent": "INVALID"}, {"summary": None}, {"confidence_score": .99}):
                    invalid = await review(client, ident, version=1, action="save", edits=edits, reason="Test")
                    assert invalid.status_code == 422
                needs_reason = await review(client, ident, version=1, action="save", edits={"contact_name": "Demo"})
                assert needs_reason.json()["error"]["code"] == "review_reason_required"
                saved = await review(
                    client, ident, version=1, action="save", reason="Verified synthetic identity",
                    edits={"contact_name": "Demo", "email": "sample@example.org", "company_domain": "example.org"},
                )
                assert saved.status_code == 200
                assert saved.json()["version"] == 2
                stale = await review(client, ident, version=1, action="reject", reason="Already edited")
                assert stale.status_code == 409
                assert (await review(client, ident, version=2, action="reject", reason="Rejected as a test")).status_code == 200
                assert (await review(client, ident, version=3, action="approve", reason="Already rejected")).status_code == 409
            async with client_for(create_app(settings)) as client:
                lead = (await client.get("/api/leads/" + ident)).json()
                assert lead["initial"] == original
                assert lead["status"] == "REJECTED"
                assert lead["extracted"]["missing_fields"] == ["company_name", "budget"]
                assert lead["extracted"]["confidence_score"] == original["extracted"]["confidence_score"]
                assert lead["enrichment"]["website_title"] == "Example"
                assert [entry["outcome"] for entry in lead["reviews"]] == ["save", "reject"]
                assert any(e["details"].get("review_version") == 2 for e in lead["trace"])
                assert lead["delivery"]["state"] == "NOT_APPLICABLE"
                replay = await client.post("/api/ingest", json={"source": "dm", "raw_text": "Synthetic review inquiry"})
                assert replay.status_code == 200 and replay.json() == original
    run_database(run())


def test_approved_lead_sends_once_with_persistent_failure_timeout_and_manual_retry():
    async def run():
        async with isolated_postgres(webhook_requests_per_minute=240) as settings:
            app = create_app(settings)
            receiver = WebhookFixture(503, SafeHTTPError("TIMEOUT"), 204)
            async with client_for(app) as client:
                app.state.webhooks.http = receiver
                original = await ingest_pending(client)
                ident = original["lead_id"]
                path = "/api/leads/" + ident
                configured = await client.put("/api/settings/webhook", json={"url": SECRET_URL})
                assert configured.json() == {"enabled": True, "destination_origin": "https://example.org", "version": 1}
                first, second = await asyncio.gather(*(
                    review(client, ident, version=1, action="approve", reason="Synthetic approval") for _ in range(2)
                ))
                assert sorted([first.status_code, second.status_code]) == [200, 409]
                failed = await request_until(client, path, lambda value: value["delivery"]["state"] == "FAILED")
                assert failed["initial"] == original and failed["status"] == "APPROVED"
                both = await asyncio.gather(*(client.post(path + "/webhook/retry") for _ in range(2)))
                assert sorted(response.status_code for response in both) in ([202, 202], [202, 409])
                await request_until(client, path, lambda value: value["delivery"]["state"] == "UNKNOWN")
                assert (await client.post(path + "/webhook/retry")).status_code == 202
                done = await request_until(client, path, lambda value: value["delivery"]["state"] == "DELIVERED")
                assert [a["http_status"] for a in done["delivery"]["attempts"]] == [503, None, 204]
                assert [a["outcome"] for a in done["delivery"]["attempts"]] == ["FAILED", "UNKNOWN", "DELIVERED"]
                assert all(a["duration_ms"] >= 0 for a in done["delivery"]["attempts"])
                assert len(receiver.calls) == 3
                assert {call[2]["idempotency_key"] for call in receiver.calls} == {done["delivery"]["event_id"]}
                assert all(call[0] == "POST" and call[2]["read_body"] is False for call in receiver.calls)
                outbound = json.loads(receiver.calls[0][2]["content"])
                assert set(outbound) == {"lead_id", "status", "extracted", "enrichment", "routing_reason"}
                assert outbound["status"] == "APPROVED"
                assert "fixture-token" not in json.dumps(done)
                assert "/private-fixture/" not in json.dumps(done)
                assert (await client.post(path + "/webhook/retry")).status_code == 409
    run_database(run())


def test_auto_qualified_lead_creates_outbox_and_is_delivered_automatically():
    async def run():
        async with isolated_postgres(webhook_requests_per_minute=240) as settings:
            settings = settings.model_copy(update={"gemini_api_key": SecretStr("test-only-key")})
            app = create_app(settings, provider_transport=httpx.MockTransport(lambda _: provider_output(VALID)))
            receiver = WebhookFixture(201)
            dns = FixtureDNS({("example.org", "MX"): DNSResult("ok", ("10 mx.example.org.",)),
                              ("mx.example.org.", "A"): DNSResult("ok", ("93.184.216.34",))})
            async with client_for(app) as client:
                app.state.pipeline.enricher = Enricher(settings, dns, FixtureWebsite(SafeResponse(200, "text/html", b"")))
                app.state.webhooks.http = receiver
                assert (await client.put("/api/settings/webhook", json={"url": SECRET_URL})).status_code == 200
                intake = await client.post("/api/ingest", json={"source": "email", "raw_text": RAW})
                assert intake.json()["status"] == "AUTO_QUALIFIED"
                ident = intake.json()["lead_id"]
                await request_until(client, "/api/leads/" + ident, lambda value: value["delivery"]["state"] == "DELIVERED")
                assert len(receiver.calls) == 1
                assert json.loads(receiver.calls[0][2]["content"])["status"] == "AUTO_QUALIFIED"
    run_database(run())


def test_webhook_ssrf_and_self_link_validation_redacts_input():
    async def run():
        async with isolated_postgres(public_app_origin="https://leadops-demo.example.org") as settings:
            app = create_app(settings)
            async with client_for(app) as client:
                app.state.webhooks.http = SafeHTTP(FixtureDNS({
                    ("example.org", "A"): DNSResult("ok", ("127.0.0.1",)),
                }))
                for url in (
                    "https://127.0.0.1/secret-path", "http://169.254.169.254/secret-path",
                    "https://example.org:444/secret-path", "https://example.org/secret-path",
                    "https://leadops-demo.example.org/api/ingest", "file:///secret-path",
                ):
                    result = await client.put("/api/settings/webhook", json={"url": url})
                    assert result.status_code == 422
                    assert "secret-path" not in result.text
                assert (await client.get("/api/settings/webhook")).json()["enabled"] is False
    run_database(run())


def test_destination_changes_pause_unsent_work_and_expired_delivery_is_unknown():
    async def run():
        async with isolated_postgres(webhook_requests_per_minute=240) as settings:
            async with client_for(create_app(settings)) as client:
                original = await ingest_pending(client)
            ident = UUID(original["lead_id"])
            store = LeadStore(settings)
            await store.start()
            fixture = WebhookFixture(204)
            hooks = Webhooks(store, fixture)
            try:
                result = await Reviewer(store, None).apply(ident, ReviewRequest(
                    version=1, action="approve", reason="Intent confirmed",
                ))
                assert result["webhook_status"] == "NOT_CONFIGURED"
                await hooks.configure(SECRET_URL)
                await hooks.retry(ident)
                await hooks.configure("https://python.org/other-secret")
                assert (await store.detail(ident))["delivery"]["state"] == "DESTINATION_CHANGED"
                assert not fixture.calls
                await hooks.retry(ident)
                candidates = await asyncio.gather(hooks.claim(), hooks.claim())
                claimed, = [item for item in candidates if item]
                assert claimed.url == "https://python.org/other-secret"
                async with store.connection() as conn:
                    await conn.execute("UPDATE webhook_deliveries SET lease_until = clock_timestamp() - interval '1 second'")
                assert await hooks.claim() is None
                recovered = (await store.detail(ident))["delivery"]
                assert recovered["state"] == "UNKNOWN"
                assert recovered["attempts"][0]["error_code"] == "DELIVERY_INTERRUPTED"
                assert recovered["attempts"][0]["duration_ms"] is None
                assert (await hooks.configure(None))["enabled"] is False
            finally:
                await store.close()
    run_database(run())


def test_api_miss_is_json_even_when_frontend_fallback_exists():
    async def run():
        async with isolated_postgres() as settings, client_for(create_app(settings)) as client:
            result = await client.get("/api/not-a-route/deeper")
            assert result.status_code == 404
            assert result.json()["error"]["code"] == "api_not_found"
    run_database(run())
