import asyncio
import csv
import io
import json
from time import perf_counter

import httpx
import pytest
from pydantic import SecretStr

from backend.app.config import Settings
from backend.app.extraction import fallback
from backend.app.main import create_app
from backend.app.pipeline import pack_extraction, validated_input
from backend.app.quota import ProviderQuota, QuotaDelay
from backend.app.runtime import run_database
from backend.app.schemas import IngestRequest
from backend.app.store import LeadStore
from backend.app.trace import StageTimer
from backend.tests.postgres_support import isolated_postgres
from backend.tests.test_app import client_for
from backend.tests.test_extraction import VALID, provider_output


async def request_until(client, url, predicate, timeout=30):
    async with asyncio.timeout(timeout):
        while True:
            response = await client.get(url)
            assert response.status_code == 200, response.text
            value = response.json()
            if predicate(value):
                return value
            await asyncio.sleep(0.25)


async def upload(client, text: str):
    return await client.post("/api/batches", files={"file": ("leads.csv", text.encode("utf-8"), "text/csv")})


def test_http_without_database_returns_sanitized_503_and_preserves_invalid_input_400():
    async def run():
        settings = Settings(_env_file=None, database_url=None, gemini_api_key=None)
        async with client_for(create_app(settings)) as client:
            health = await client.get("/api/health")
            unavailable = await client.post("/api/ingest", json={"source": "email", "raw_text": "Hello"})
            invalid = await client.post("/api/ingest", json={"source": "email", "raw_text": 1})
            assert health.status_code == unavailable.status_code == 503
            assert unavailable.json() == {"error": {"code": "database_unavailable", "message": "Database is unavailable"}}
            assert invalid.status_code == 400
    run_database(run())


def test_unreachable_database_connection_returns_503_without_driver_error():
    async def run():
        settings = Settings(_env_file=None, database_url="postgresql://127.0.0.1:1/postgres",
                            database_timeout_seconds=0.2)
        async with client_for(create_app(settings)) as client:
            response = await client.get("/api/health")
            assert response.status_code == 503
            assert "127.0.0.1" not in response.text
    run_database(run())


def test_batch_upload_rejects_excessive_or_non_multipart_bodies_before_storage():
    async def run():
        settings = Settings(_env_file=None, database_url=None, max_csv_bytes=25)
        async with client_for(create_app(settings)) as client:
            wrong_type = await client.post("/api/batches", content=b"not multipart")
            oversized = await upload(client, "source,raw_text\nemail," + "x" * 50)
            invalid = await client.post("/api/batches", content=b"bad multipart",
                                        headers={"Content-Type": "multipart/form-data; boundary=expected"})
            assert wrong_type.status_code == invalid.status_code == 400
            assert oversized.status_code == 413
    run_database(run())


def test_real_postgres_pending_ingest_returns_lead_id_and_retry_replays_original():
    async def run():
        async with isolated_postgres(ingest_wait_seconds=0.15) as settings:
            settings = settings.model_copy(update={"gemini_api_key": SecretStr("fixture-key")})
            release = asyncio.Event()
            calls = 0

            async def provider(_request):
                nonlocal calls
                calls += 1
                await release.wait()
                return httpx.Response(403)

            async with client_for(create_app(settings, provider_transport=httpx.MockTransport(provider))) as client:
                payload = {"source": "email", "raw_text": "Pending synthetic lead"}
                pending = await client.post("/api/ingest", json=payload)
                try:
                    assert pending.status_code == 503
                    assert pending.headers["Retry-After"] == "3"
                    assert pending.json()["error"]["code"] == "ingest_pending"
                    identifier = pending.json()["error"]["lead_id"]
                finally:
                    release.set()
                await request_until(client, "/api/leads/" + identifier, lambda lead: lead["status"] is not None)
                replay = await client.post("/api/ingest", json=payload | {"source": "dm"})
                assert replay.status_code == 200
                assert replay.json()["lead_id"] == identifier
                assert calls == 1
    run_database(run())


def test_real_postgres_concurrent_cross_channel_duplicates_and_restart():
    async def run():
        async with isolated_postgres(gemini_requests_per_minute=240) as settings:
            settings = settings.model_copy(update={"gemini_api_key": SecretStr("fixture-key")})
            calls = 0
            release = asyncio.Event()
            called = asyncio.Event()

            async def provider(_request):
                nonlocal calls
                calls += 1
                called.set()
                await release.wait()
                return provider_output(VALID | {
                    "contact_name": None, "email": None, "company_name": None,
                    "intent_evidence": "Can you quote an integration?",
                })

            app = create_app(settings, provider_transport=httpx.MockTransport(provider))
            async with client_for(app) as client:
                body = {"source": "email", "raw_text": "Café\r\nCan you quote an integration?", "external_id": "one"}
                webhook = asyncio.create_task(client.post("/api/ingest", json=body))
                try:
                    await asyncio.wait_for(called.wait(), timeout=3)
                    second = asyncio.create_task(client.post("/api/ingest", json={
                        "source": "form", "raw_text": "Cafe\u0301   Can you quote an integration?", "external_id": "two",
                    }))
                    batch = await upload(client, "source,raw_text\ndm,Café Can you quote an integration?\n"
                                                 "transcript,Café Can you quote an integration?")
                    assert batch.status_code == 202
                    batch_url = "/api/batches/" + batch.json()["batch_id"]
                    pending = (await client.get(batch_url)).json()
                    assert pending["counts"]["duplicate"] == 2
                    assert pending["state"] == "running"
                finally:
                    release.set()
                first, duplicate = await asyncio.gather(webhook, second)
                assert (first.status_code, duplicate.status_code) == (201, 200)
                assert first.json() == duplicate.json()
                assert calls == 1
                batch_value = await request_until(client, batch_url, lambda data: data["state"] == "complete")
                assert batch_value["counts"]["duplicate"] == 2

            restarted = create_app(settings, provider_transport=httpx.MockTransport(provider))
            async with client_for(restarted) as client:
                lead_id = first.json()["lead_id"]
                detail = (await client.get("/api/leads/" + lead_id)).json()
                assert detail["raw_text"] == body["raw_text"]
                assert detail["initial"] == first.json()
                assert {item["source"] for item in detail["submissions"]} == {"email", "form", "dm", "transcript"}
                assert [item["outcome"] for item in detail["trace"] if item["stage"] == "deduplication"].count("duplicate") == 3
                assert any(item["stage"] == "gemini_attempt" and item["outcome"] == "passed" for item in detail["trace"])
                assert (await client.get(batch_url)).json() == batch_value
                assert (await client.post("/api/ingest", json=body)).status_code == 200
                assert calls == 1
                async with restarted.state.store.connection() as conn:
                    deliveries = await (await conn.execute("SELECT count(*) AS total FROM webhook_deliveries")).fetchone()
                    assert deliveries["total"] == 0
    run_database(run())


def test_real_postgres_30_row_batch_paces_provider_and_isolates_invalid_rows():
    async def run():
        async with isolated_postgres(gemini_requests_per_minute=240, gemini_requests_per_day=100,
                                     gemini_input_tokens_per_minute=100000, pipeline_concurrency=2) as settings:
            settings = settings.model_copy(update={"gemini_api_key": SecretStr("fixture-key")})
            starts = []
            active = peak = 0

            async def provider(request):
                nonlocal active, peak
                raw = json.loads(request.content)["contents"][0]["parts"][0]["text"]
                starts.append(perf_counter())
                active += 1
                peak = max(peak, active)
                try:
                    await asyncio.sleep(0.55)
                    if raw.endswith("plan 13?"):
                        return httpx.Response(403)
                    return provider_output(VALID | {
                        "contact_name": None, "email": None, "company_name": None, "intent_evidence": "Can you quote",
                    })
                finally:
                    active -= 1

            app = create_app(settings, provider_transport=httpx.MockTransport(provider))
            async with client_for(app) as client:
                rows = [f"email,Can you quote plan {i}?" for i in range(25)]
                rows += ["unknown,wrong source", "email, ", "dm,no,extra", "dm,Can you quote plan 2?",
                         "form,Can you quote plan 3?"]
                response = await upload(client, "source,raw_text\n" + "\n".join(rows))
                assert response.status_code == 202
                assert response.json()["total_rows"] == 30
                batch_url = "/api/batches/" + response.json()["batch_id"]
                progress = (await client.get(batch_url)).json()
                assert progress["state"] != "complete"
                value = await request_until(client, batch_url, lambda data: data["state"] == "complete")
                assert value["counts"] == {"queued": 0, "running": 0, "processed": 25, "duplicate": 2, "failed": 3}
                assert {row["error_code"] for row in value["rows"] if row["state"] == "failed"} == {
                    "invalid_source", "invalid_raw_text", "invalid_column_count",
                }
                assert len(starts) == 25
                assert peak == 2
                assert min(second - first for first, second in zip(starts, starts[1:])) >= 0.20
                failed_extraction = value["rows"][13]
                detail = (await client.get("/api/leads/" + failed_extraction["lead_id"])).json()
                assert detail["status"] == "NEEDS_REVIEW"
                assert "GEMINI_AUTH_ERROR" in detail["routing_reason"]
                async with app.state.store.connection() as conn:
                    done = await (await conn.execute("SELECT finished_at FROM batches")).fetchone()
                    assert done["finished_at"] is not None
    run_database(run())


def test_real_postgres_429_cooldown_is_persisted_and_protects_other_rows():
    async def run():
        async with isolated_postgres(gemini_requests_per_minute=240, max_batch_wait_seconds=1) as settings:
            settings = settings.model_copy(update={"gemini_api_key": SecretStr("fixture-key")})
            calls = 0

            def provider(_request):
                nonlocal calls
                calls += 1
                return httpx.Response(429, headers={"Retry-After": "30"})

            app = create_app(settings, provider_transport=httpx.MockTransport(provider))
            async with client_for(app) as client:
                response = await upload(client, "source,raw_text\nemail,First live-like case\nform,Second case")
                value = await request_until(client, "/api/batches/" + response.json()["batch_id"],
                                            lambda data: data["state"] == "complete")
                assert calls == 1
                assert value["counts"]["failed"] == value["counts"]["processed"] == 1
                assert "GEMINI_PROVIDER_COOLDOWN" in {row["error_code"] for row in value["rows"]}
                async with app.state.store.connection() as conn:
                    ledger = await (await conn.execute(
                        "SELECT reserved_requests, cooldown_until > clock_timestamp() AS cooling FROM provider_usage",
                    )).fetchone()
                assert ledger == {"reserved_requests": 1, "cooling": True}
    run_database(run())


def test_real_postgres_token_daily_and_rolling_limits():
    async def run():
        async with isolated_postgres(gemini_requests_per_minute=2, gemini_requests_per_day=3,
                                     gemini_input_tokens_per_minute=100) as settings:
            db = LeadStore(settings)
            await db.start()
            quota = ProviderQuota(db)
            try:
                await quota.reserve(75)
                with pytest.raises(QuotaDelay, match="GEMINI_TOKEN_PACING"):
                    await quota.reserve(30)
                async with db.connection() as conn:
                    await conn.execute("UPDATE provider_usage SET last_request_at = NULL")
                await quota.reserve(20)
                async with db.connection() as conn:
                    await conn.execute("UPDATE provider_usage SET last_request_at = NULL")
                with pytest.raises(QuotaDelay, match="GEMINI_REQUEST_PACING"):
                    await quota.reserve(1)
                async with db.connection() as conn:
                    await conn.execute("UPDATE provider_usage SET last_request_at = NULL, minute_reservations = '[]'")
                await quota.reserve(1)
                with pytest.raises(QuotaDelay, match="GEMINI_DAILY_LIMIT"):
                    await quota.reserve(1)
            finally:
                await db.close()
    run_database(run())


def test_real_postgres_restart_reclaims_expired_work_from_checkpoint_and_fences_stale_claim():
    async def run():
        async with isolated_postgres() as settings:
            db = LeadStore(settings)
            await db.start()
            try:
                lead = IngestRequest(source="email", raw_text="An interrupted request")
                lead_id, _ = await db.submit(lead, validated_input(StageTimer("input_validation"), lead))
                claim = await db.claim(True)
                saved = pack_extraction(fallback("CHECKPOINT_FIXTURE"), StageTimer("extraction").finish("fallback"))
                assert await db.checkpoint(claim, saved)
                async with db.connection() as conn:
                    await conn.execute("UPDATE leads SET lease_until = clock_timestamp() - interval '1 second'")
                assert not await db.checkpoint(claim, saved)
            finally:
                await db.close()
            async with client_for(create_app(settings)) as client:
                data = await request_until(client, f"/api/leads/{lead_id}", lambda data: data["status"] is not None)
                assert data["status"] == "NEEDS_REVIEW"
                assert "CHECKPOINT_FIXTURE" in data["routing_reason"]
                assert any(event["stage"] == "recovery" and event["details"]["checkpoint_available"]
                           for event in data["trace"])
    run_database(run())


def test_real_postgres_filtered_list_and_export_cover_all_rows_and_escape_cells():
    async def run():
        async with isolated_postgres() as settings, client_for(create_app(settings)) as client:
            for raw in ("Sales inquiry one", "Sales inquiry two", "!!!"):
                response = await client.post("/api/ingest", json={
                    "source": "email", "raw_text": raw, "external_id": "=1+1",
                })
                assert response.status_code == 201
            result = (await client.get("/api/leads?status=NEEDS_REVIEW&limit=1")).json()
            assert result["total"] == 2 and len(result["items"]) == 1
            assert result["items"][0]["fallback_confidence"] is True
            page2 = (await client.get("/api/leads?status=NEEDS_REVIEW&limit=1&offset=1")).json()
            assert result["items"][0]["lead_id"] != page2["items"][0]["lead_id"]
            assert (await client.get("/api/leads?status=APPROVED")).json()["total"] == 0
            response = await client.get("/api/leads/export.csv?status=NEEDS_REVIEW")
            records = list(csv.DictReader(io.StringIO(response.text)))
            assert [r["lead_id"] for r in records] == [result["items"][0]["lead_id"], page2["items"][0]["lead_id"]]
            assert all(record["external_id"] == "'=1+1" for record in records)
    run_database(run())
