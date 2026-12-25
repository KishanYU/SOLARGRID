"""Tests for /api/health and database connectivity checks (without mutating existing DB)."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError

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


def test_mysql_error_handlers_map_trigger_duplicate_and_operational_errors(monkeypatch):
    def _override_db():
        yield _HealthySession()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)

        # Simulate MySQL SIGNAL SQLSTATE '45000' (errno 1644) from CHECK_SELLER trigger
        class _TriggerOrig(Exception):
            args = (1644, "Seller must be a prosumer with an active meter")

        def _raise_trigger(*_args, **_kwargs):
            raise IntegrityError("INSERT", {}, _TriggerOrig())

        monkeypatch.setattr("app.routers.health.validate_database_connection", _raise_trigger)
        trig_resp = client.get("/api/health")
        assert trig_resp.status_code == 400
        assert trig_resp.json()["error"]["code"] == "DATABASE_RULE_VIOLATION"
        assert "Seller must be a prosumer" in trig_resp.json()["error"]["message"]

        # Simulate MySQL duplicate key (errno 1062)
        class _DupOrig(Exception):
            args = (1062, "Duplicate entry")

        def _raise_dup(*_args, **_kwargs):
            raise IntegrityError("INSERT", {}, _DupOrig())

        monkeypatch.setattr("app.routers.health.validate_database_connection", _raise_dup)
        dup_resp = client.get("/api/health")
        assert dup_resp.status_code == 409
        assert dup_resp.json()["error"]["code"] == "DATABASE_CONSTRAINT_ERROR"

        # Simulate database OperationalError -> 503 without leaking credentials
        def _raise_op(*_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("mysql_pwd_secret"))

        monkeypatch.setattr("app.routers.health.validate_database_connection", _raise_op)
        op_resp = client.get("/api/health")
        assert op_resp.status_code == 503
        assert op_resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert "mysql_pwd_secret" not in op_resp.text
    finally:
        app.dependency_overrides.clear()
