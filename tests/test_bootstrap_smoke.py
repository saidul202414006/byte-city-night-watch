"""Initial health smoke test verifying package & FastAPI bootstrap."""

from fastapi.testclient import TestClient

from night_watch.main import app


def test_root_returns_ok() -> None:
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["endpoints"]["decide"] == "/decide"


def test_health_returns_ok() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
