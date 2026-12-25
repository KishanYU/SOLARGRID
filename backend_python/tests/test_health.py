"""Tests for /api/health and database connectivity checks (without mutating existing DB)."""

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app


class _HealthySession:
    def execute(self, _stmt):
        return 1

    def rollback(self):
        pass

    def close(self):
        pass


def test_health_endpoint_connected():
    def _override_db():
        yield _HealthySession()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["database"] == "connected"
        assert "apiVersion" in body
        assert "DB_PASSWORD" not in str(body)
        assert "solar_microgrid_db" not in str(body)
    finally:
        app.dependency_overrides.clear()


def test_health_endpoint_disconnected(monkeypatch):
    def _override_db():
        yield _HealthySession()

    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr("app.routers.health.validate_database_connection", lambda _db=None: False)
    try:
        client = TestClient(app)
        response = client.get("/api/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["database"] == "disconnected"
        assert "apiVersion" in body
    finally:
        app.dependency_overrides.clear()
