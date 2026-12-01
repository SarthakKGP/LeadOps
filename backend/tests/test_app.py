from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_and_swagger():
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/docs").status_code == 200
        assert "/api/health" in client.get("/openapi.json").json()["paths"]
