"""End-to-end integration tests replicating the React frontend Axios flows against FastAPI."""

from fastapi.testclient import TestClient

from app.config import Settings

FRONTEND_ORIGIN = "http://localhost:5173"


def test_cors_preflight_and_production_origin_validation():
    prod_settings = Settings(
        JWT_SECRET_KEY="prod-secret-key-with-at-least-32-characters-000",
        ENVIRONMENT="production",
        FRONTEND_URL="https://solargrid.example.com/",
    )
    prod_settings.validate_runtime_security()
    assert prod_settings.cors_origins == ["https://solargrid.example.com"]
    assert prod_settings.is_production is True

    bad_prod = Settings(
        JWT_SECRET_KEY="prod-secret-key-with-at-least-32-characters-000",
        ENVIRONMENT="production",
        FRONTEND_URL="*",
    )
    try:
        bad_prod.validate_runtime_security()
        raise AssertionError("Expected wildcard CORS rejection in production")
    except RuntimeError:
        pass


def test_full_frontend_workflows_for_all_three_roles(isolated_app):
    # 1. ADMIN workflow mirroring AuthContext -> AdminDashboard -> Households -> Meters -> Users -> Energy -> Marketplace -> Settlements -> Analytics
    with TestClient(isolated_app) as admin_client:
        # Initial AuthContext session check returns 401 cleanly
        assert admin_client.get("/api/auth/me", headers={"Origin": FRONTEND_ORIGIN}).status_code == 401

        # Preflight OPTIONS for POST /api/contracts with X-XSRF-TOKEN
        preflight = admin_client.options(
            "/api/contracts",
            headers={
                "Origin": FRONTEND_ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-xsrf-token",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == FRONTEND_ORIGIN
        assert preflight.headers.get("access-control-allow-credentials") == "true"

        # Login (CSRF exempt, matching client.js)
        login_res = admin_client.post(
            "/api/auth/login",
            headers={"Origin": FRONTEND_ORIGIN},
            json={"email": "admin@solargrid.local", "password": "AdminPass123!"},
        )
        assert login_res.status_code == 200
        assert login_res.headers.get("access-control-allow-origin") == FRONTEND_ORIGIN
        csrf = login_res.json()["data"]["csrfToken"]
        write_headers = {"Origin": FRONTEND_ORIGIN, "X-XSRF-TOKEN": csrf}

        # AuthContext restoreSession calls /me then /csrf-token
        me = admin_client.get("/api/auth/me", headers={"Origin": FRONTEND_ORIGIN}).json()["data"]
        assert me["userRole"] == "ADMIN" and me["houseId"] is None
        csrf2 = admin_client.get("/api/auth/csrf-token", headers={"Origin": FRONTEND_ORIGIN}).json()["data"]["csrfToken"]
        write_headers["X-XSRF-TOKEN"] = csrf2

        # AdminDashboard parallel calls
        assert admin_client.get("/api/dashboard/summary").status_code == 200
        assert admin_client.get("/api/dashboard/generation").status_code == 200
        assert admin_client.get("/api/dashboard/consumption").status_code == 200
        assert admin_client.get("/api/dashboard/trading").status_code == 200
        assert admin_client.get("/api/dashboard/recent-activity", params={"limit": 6}).status_code == 200

        # Households -> Meters -> Users
        new_hh = admin_client.post(
            "/api/households",
            headers=write_headers,
            json={"ownerName": "E2E Solar House", "address": "Indiranagar", "role": "PROSUMER"},
        )
        assert new_hh.status_code == 201
        hh_id = new_hh.json()["data"]["HouseID"]

        new_meter = admin_client.post(
            "/api/meters",
            headers=write_headers,
            json={
                "houseId": hh_id,
                "meterNumber": "MTR-E2E-1",
                "installationDate": "2026-02-01",
                "meterStatus": "ACTIVE",
            },
        )
        assert new_meter.status_code == 201
        meter_id = new_meter.json()["data"]["MeterID"]

        new_user = admin_client.post(
            "/api/auth/users",
            headers=write_headers,
            json={
                "name": "E2E Prosumer",
                "email": "e2e.prosumer@solargrid.local",
                "password": "E2EPassword123!",
                "userRole": "PROSUMER",
                "houseId": hh_id,
                "accountStatus": "ACTIVE",
            },
        )
        assert new_user.status_code == 201

        # Energy Monitoring calls
        assert (
            admin_client.post(
                "/api/generation",
                headers=write_headers,
                json={"meterId": meter_id, "generationDate": "2026-02-02", "unitsGenerated": 25.0},
            ).status_code
            == 201
        )
        assert (
            admin_client.post(
                "/api/consumption",
                headers=write_headers,
                json={"meterId": meter_id, "consumptionDate": "2026-02-02", "unitsConsumed": 5.0},
            ).status_code
            == 201
        )
        assert admin_client.get("/api/generation/balance").status_code == 200
        assert admin_client.get("/api/dashboard/energy-balance", params={"month": "2026-02"}).status_code == 200

        # Marketplace & Settlements
        parts = admin_client.get("/api/contracts/participants").json()["data"]
        assert hh_id in {s["houseId"] for s in parts["eligibleSellers"]}
        contract = admin_client.post(
            "/api/contracts",
            headers=write_headers,
            json={
                "sellerHouseId": hh_id,
                "buyerHouseId": 2,
                "contractDate": "2026-02-03",
                "unitsAgreed": 10.0,
                "pricePerUnit": 5.0,
                "contractStatus": "ACTIVE",
            },
        )
        assert contract.status_code == 201
        cid = contract.json()["data"]["ContractID"]
        assert admin_client.get(f"/api/contracts/{cid}").status_code == 200

        # Exceeding remainingUnits returns details.remainingUnits for client.js getApiErrorMessage
        exceed = admin_client.post(
            "/api/settlements",
            headers=write_headers,
            json={
                "contractId": cid,
                "settlementMonth": "February 2026",
                "unitsTransferred": 12.0,
                "settlementStatus": "PAID",
            },
        )
        assert exceed.status_code == 400
        assert exceed.json()["error"]["details"]["remainingUnits"] == 10.0

        ok_sett = admin_client.post(
            "/api/settlements",
            headers=write_headers,
            json={
                "contractId": cid,
                "settlementMonth": "February 2026",
                "unitsTransferred": 6.0,
                "settlementStatus": "PAID",
            },
        )
        assert ok_sett.status_code == 201

        # Logout
        assert admin_client.post("/api/auth/logout", headers=write_headers).status_code == 200
        assert admin_client.get("/api/auth/me").status_code == 401

    # 2. PROSUMER workflow
    with TestClient(isolated_app) as prosumer_client:
        p_login = prosumer_client.post(
            "/api/auth/login",
            headers={"Origin": FRONTEND_ORIGIN},
            json={"email": "rahul@solargrid.local", "password": "ProsumerPass123!"},
        )
        assert p_login.status_code == 200
        p_headers = {
            "Origin": FRONTEND_ORIGIN,
            "X-XSRF-TOKEN": p_login.json()["data"]["csrfToken"],
        }
        assert prosumer_client.get("/api/dashboard/summary").status_code == 200
        assert prosumer_client.get("/api/meters", params={"page": 1, "limit": 100}).status_code == 200
        assert prosumer_client.get("/api/generation", params={"page": 1, "limit": 8}).status_code == 200
        assert prosumer_client.get("/api/consumption", params={"page": 1, "limit": 8}).status_code == 200
        assert prosumer_client.get("/api/contracts/participants").status_code == 200
        assert prosumer_client.get("/api/settlements").status_code == 200
        assert prosumer_client.post("/api/auth/logout", headers=p_headers).status_code == 200

    # 3. CONSUMER workflow (including AnalyticsPage parallel calls)
    with TestClient(isolated_app) as consumer_client:
        c_login = consumer_client.post(
            "/api/auth/login",
            headers={"Origin": FRONTEND_ORIGIN},
            json={"email": "ananya@solargrid.local", "password": "ConsumerPass123!"},
        )
        assert c_login.status_code == 200
        c_headers = {
            "Origin": FRONTEND_ORIGIN,
            "X-XSRF-TOKEN": c_login.json()["data"]["csrfToken"],
        }
        assert consumer_client.get("/api/dashboard/summary").status_code == 200
        assert consumer_client.get("/api/contracts/eligible-sellers").status_code == 200
        assert consumer_client.get("/api/dashboard/generation").status_code == 200
        assert consumer_client.get("/api/dashboard/consumption").status_code == 200
        assert consumer_client.get("/api/dashboard/trading").status_code == 200
        assert consumer_client.get("/api/dashboard/energy-balance").status_code == 200
        assert consumer_client.get("/api/settlements").status_code == 200
        assert consumer_client.post("/api/auth/logout", headers=c_headers).status_code == 200
