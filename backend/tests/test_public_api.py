import asyncio

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.public_api import PublicLimits
from backend.tests.fake_store import FixtureStore
from backend.tests.test_app import client_for


def test_per_peer_writes_and_global_reads_have_separate_limits():
    settings = Settings(_env_file=None, public_requests_per_minute_global=3,
                        public_mutations_per_minute_per_ip=1, public_mutations_per_minute_global=2)
    limits = PublicLimits(settings)
    assert limits.admit("a", True) is None
    assert limits.admit("a", True)
    assert limits.admit("b", True) is None
    assert limits.admit("c", True)
    assert limits.admit("c", False) is None
    assert limits.admit("d", False)
    assert len(limits.clients) == 3


def test_public_throttle_rejects_before_ingest_and_ignores_untrusted_forwarding():
    async def run():
        settings = Settings(_env_file=None, gemini_api_key=None, public_mutations_per_minute_per_ip=1)
        store = FixtureStore(settings)
        async with client_for(create_app(settings, store=store)) as client:
            first = await client.post("/api/ingest", json={"source": "form", "raw_text": "First fixture"})
            second = await client.post("/api/ingest", headers={"X-Forwarded-For": "192.0.2.1"},
                                       json={"source": "form", "raw_text": "Second fixture"})
            assert first.status_code == 201
            assert second.status_code == 429
            assert 1 <= int(second.headers["Retry-After"]) <= 60
            assert second.json()["error"]["code"] == "rate_limited"
            assert len(store.records) == 1
            assert second.headers["Cache-Control"] == "no-store"
            health = await client.get("/api/health")
            assert health.status_code == 200
            assert health.headers["X-Content-Type-Options"] == "nosniff"
    asyncio.run(run())
