"""Isolated tests for Phase 6 Energy Generation, Consumption, and Balance APIs."""

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.energy import EnergyConsumption, EnergyGeneration
from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.user import UserAccount
from app.utils.security import hash_password


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"X-XSRF-TOKEN": resp.json()["data"]["csrfToken"]}


def test_generation_crud_filtering_validation_and_nullable_meter(isolated_app):
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")

        # Admin lists all generation rows
        list_resp = admin.get("/api/generation", params={"page": 1, "limit": 8})
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert body["success"] is True
        assert body["pagination"]["total"] == 2
        assert set(body["data"][0].keys()) == {
            "GenerationID",
            "MeterID",
            "GenerationDate",
            "UnitsGenerated",
            "HouseID",
            "OwnerName",
            "MeterNumber",
        }

        # Filter by houseId and date range
        filtered = admin.get(
            "/api/generation",
            params={"houseId": 1, "startDate": "2026-02-01", "endDate": "2026-02-01"},
        )
        assert filtered.status_code == 200
        assert len(filtered.json()["data"]) == 1
        assert filtered.json()["data"][0]["MeterNumber"] == "MTR1001"

        # Invalid date & invalid range
        assert admin.get("/api/generation", params={"startDate": "2026-02-30"}).status_code == 400
        assert (
            admin.get(
                "/api/generation",
                params={"startDate": "2026-02-10", "endDate": "2026-02-01"},
            ).status_code
            == 400
        )

        # Create generation with 0.00 units (allowed by CHECK >= 0)
        zero_resp = admin.post(
            "/api/generation",
            headers=headers,
            json={
                "meterId": 1,
                "generationDate": "2026-02-02",
                "unitsGenerated": 0,
            },
        )
        assert zero_resp.status_code == 201
        assert zero_resp.json()["data"]["UnitsGenerated"] == 0.0

        # Reject negative units, > 2 decimals, invalid date, missing meter, consumer-only meter
        assert (
            admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 1, "generationDate": "2026-02-02", "unitsGenerated": -0.01},
            ).status_code
            == 400
        )
        assert (
            admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 1, "generationDate": "2026-02-02", "unitsGenerated": 10.123},
            ).status_code
            == 400
        )
        assert (
            admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 1, "generationDate": "2026-02-30", "unitsGenerated": 5.0},
            ).status_code
            == 400
        )
        assert (
            admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 9999, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
            ).status_code
            == 404
        )
        consumer_meter_err = admin.post(
            "/api/generation",
            headers=headers,
            json={"meterId": 2, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
        )
        assert consumer_meter_err.status_code == 400
        assert consumer_meter_err.json()["error"]["code"] == "INVALID_PROSUMER_METER"

        # Nullable MeterID preserved for ADMIN writes & reads
        null_meter_resp = admin.post(
            "/api/generation",
            headers=headers,
            json={"meterId": None, "generationDate": "2026-02-03", "unitsGenerated": 4.25},
        )
        assert null_meter_resp.status_code == 201
        null_row = null_meter_resp.json()["data"]
        assert null_row["MeterID"] is None
        assert null_row["HouseID"] is None
        assert null_row["OwnerName"] is None
        assert null_row["MeterNumber"] is None
        assert null_row["UnitsGenerated"] == 4.25


def test_consumption_crud_and_nullable_meter(isolated_app):
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")

        list_resp = admin.get("/api/consumption", params={"page": 1, "limit": 8})
        assert list_resp.status_code == 200
        assert list_resp.json()["pagination"]["total"] == 2
        assert set(list_resp.json()["data"][0].keys()) == {
            "ConsumptionID",
            "MeterID",
            "ConsumptionDate",
            "UnitsConsumed",
            "HouseID",
            "OwnerName",
            "MeterNumber",
        }

        # Zero units allowed, negative rejected, missing meter 404
        assert (
            admin.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 2, "consumptionDate": "2026-02-02", "unitsConsumed": 0},
            ).status_code
            == 201
        )
        assert (
            admin.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 2, "consumptionDate": "2026-02-02", "unitsConsumed": -1.5},
            ).status_code
            == 400
        )
        assert (
            admin.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 9999, "consumptionDate": "2026-02-02", "unitsConsumed": 2.0},
            ).status_code
            == 404
        )

        # Nullable MeterID preserved for ADMIN
        null_cons = admin.post(
            "/api/consumption",
            headers=headers,
            json={"meterId": None, "consumptionDate": "2026-02-03", "unitsConsumed": 3.5},
        )
        assert null_cons.status_code == 201
        assert null_cons.json()["data"]["MeterID"] is None
        assert null_cons.json()["data"]["MeterNumber"] is None


def test_role_based_access_isolation_and_idor_protection(isolated_app, db_session: Session):
    # Unauthenticated access rejected
    with TestClient(isolated_app) as anon:
        assert anon.get("/api/generation").status_code == 401
        assert anon.get("/api/consumption").status_code == 401
        assert anon.get("/api/generation/balance").status_code == 401

    # PROSUMER (House #1, Meter #1)
    with TestClient(isolated_app) as prosumer:
        headers = _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")

        # Sees only House #1 generation & consumption
        g_list = prosumer.get("/api/generation")
        assert g_list.status_code == 200
        assert {row["HouseID"] for row in g_list.json()["data"]} == {1}

        c_list = prosumer.get("/api/consumption")
        assert c_list.status_code == 200
        assert {row["HouseID"] for row in c_list.json()["data"]} == {1}

        # IDOR query param ?houseId=2 rejected with 403
        assert prosumer.get("/api/generation", params={"houseId": 2}).status_code == 403
        assert prosumer.get("/api/consumption", params={"houseId": 2}).status_code == 403
        assert prosumer.get("/api/generation/balance", params={"houseId": 2}).status_code == 403

        # Can create generation & consumption for own meter (or omitting meterId)
        ok_gen = prosumer.post(
            "/api/generation",
            headers=headers,
            json={"meterId": 1, "generationDate": "2026-02-02", "unitsGenerated": 12.25},
        )
        assert ok_gen.status_code == 201
        ok_cons = prosumer.post(
            "/api/consumption",
            headers=headers,
            json={"consumptionDate": "2026-02-02", "unitsConsumed": 6.5},
        )
        assert ok_cons.status_code == 201
        assert ok_cons.json()["data"]["MeterID"] == 1

        # IDOR write: trying to log for Meter #3 or missing Meter #9999 -> 403
        assert (
            prosumer.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 3, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
            ).status_code
            == 403
        )
        assert (
            prosumer.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 9999, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
            ).status_code
            == 403
        )
        assert (
            prosumer.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 2, "consumptionDate": "2026-02-02", "unitsConsumed": 5.0},
            ).status_code
            == 403
        )

    # CONSUMER (House #2, Meter #2)
    with TestClient(isolated_app) as consumer:
        headers = _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")

        # Blocked from viewing or creating solar generation
        assert consumer.get("/api/generation").status_code == 403
        assert (
            consumer.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 2, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
            ).status_code
            == 403
        )

        # Sees only House #2 consumption
        c_list = consumer.get("/api/consumption")
        assert c_list.status_code == 200
        assert {row["HouseID"] for row in c_list.json()["data"]} == {2}

        # Can log own consumption, blocked from Meter #1
        assert (
            consumer.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 2, "consumptionDate": "2026-02-02", "unitsConsumed": 7.5},
            ).status_code
            == 201
        )
        assert (
            consumer.post(
                "/api/consumption",
                headers=headers,
                json={"meterId": 1, "consumptionDate": "2026-02-02", "unitsConsumed": 7.5},
            ).status_code
            == 403
        )

    # Prosumer household without assigned meter cannot create generation with meterId=None
    hh_no_meter = Household(OwnerName="No Meter", Address="Test", Role="PROSUMER")
    db_session.add(hh_no_meter)
    db_session.flush()
    no_meter_user = UserAccount(
        HouseID=hh_no_meter.HouseID,
        Name="No Meter",
        Email="nometer@solargrid.local",
        PasswordHash=hash_password("NoMeterPass123!", rounds=4),
        UserRole="PROSUMER",
        AccountStatus="ACTIVE",
    )
    db_session.add(no_meter_user)
    db_session.commit()

    with TestClient(isolated_app) as no_meter_client:
        headers = _login(no_meter_client, "nometer@solargrid.local", "NoMeterPass123!")
        resp = no_meter_client.post(
            "/api/generation",
            headers=headers,
            json={"meterId": None, "generationDate": "2026-02-02", "unitsGenerated": 5.0},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "METER_NOT_ASSIGNED"


def test_energy_balance_decimal_precision_and_empty_dataset(isolated_app, db_session: Session):
    # Add 0.10 and 0.20 readings to House #5 to verify Decimal precision (0.30 exact, no float drift)
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")
        for val in ("0.10", "0.20"):
            r = admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 5, "generationDate": "2026-02-02", "unitsGenerated": val},
            )
            assert r.status_code == 201

        r_cons = admin.post(
            "/api/consumption",
            headers=headers,
            json={"meterId": 5, "consumptionDate": "2026-02-02", "unitsConsumed": "0.05"},
        )
        assert r_cons.status_code == 201

        # Add a separate January reading to test period isolation (must NOT blend into February!)
        assert (
            admin.post(
                "/api/generation",
                headers=headers,
                json={"meterId": 1, "generationDate": "2026-01-15", "unitsGenerated": "100.00"},
            ).status_code
            == 201
        )

        # Default balance uses latest active month (February 2026)
        bal_resp = admin.get("/api/generation/balance")
        assert bal_resp.status_code == 200
        bal = bal_resp.json()["data"]
        assert bal["reportingPeriod"]["label"] == "February 2026"
        assert bal["reportingPeriod"]["monthKey"] == "2026-02"

        # Verify House #5 exact decimal arithmetic: 0.10 + 0.20 - 0.05 = 0.25
        h5 = next(h for h in bal["households"] if h["houseId"] == 5)
        assert h5["generatedUnits"] == 0.3
        assert h5["consumedUnits"] == 0.05
        assert h5["surplusUnits"] == 0.25
        assert h5["deficitUnits"] == 0.0

        # House #1 in Feb has 15.50 gen, 8.00 cons -> 7.50 surplus (Jan 100.00 excluded!)
        h1 = next(h for h in bal["households"] if h["houseId"] == 1)
        assert h1["generatedUnits"] == 15.5
        assert h1["surplusUnits"] == 7.5

        # Explicit month filter for January 2026
        jan_bal = admin.get("/api/generation/balance", params={"month": "2026-01"}).json()["data"]
        assert jan_bal["reportingPeriod"]["label"] == "January 2026"
        assert jan_bal["totals"]["generatedUnits"] == 100.0
        assert jan_bal["totals"]["consumedUnits"] == 0.0

        # Invalid month format -> 400
        assert admin.get("/api/generation/balance", params={"month": "2026-13"}).status_code == 400

        # Monthly history contains both February 2026 and January 2026 rows
        months_in_hist = {(row["monthKey"], row["houseId"]) for row in bal["monthlyHistory"]}
        assert ("2026-01", 1) in months_in_hist
        assert ("2026-02", 5) in months_in_hist

    # Prosumer balance scoped strictly to own household (#1)
    with TestClient(isolated_app) as prosumer:
        _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")
        p_bal = prosumer.get("/api/generation/balance").json()["data"]
        assert [h["houseId"] for h in p_bal["households"]] == [1]
        assert p_bal["totals"]["surplusUnits"] == 7.5

    # Consumer balance scoped strictly to own household (#2) and excludes generation
    with TestClient(isolated_app) as consumer:
        _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        c_bal = consumer.get("/api/generation/balance").json()["data"]
        assert [h["houseId"] for h in c_bal["households"]] == [2]
        assert c_bal["totals"]["generatedUnits"] == 0.0
        assert c_bal["totals"]["consumedUnits"] == 14.0
        assert c_bal["totals"]["deficitUnits"] == 14.0

    # Empty energy dataset handling
    db_session.execute(delete(EnergyGeneration))
    db_session.execute(delete(EnergyConsumption))
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        empty_gen = admin.get("/api/generation").json()
        assert empty_gen["data"] == []
        assert empty_gen["pagination"]["total"] == 0

        empty_bal = admin.get("/api/generation/balance").json()["data"]
        assert empty_bal["totals"] == {
            "generatedUnits": 0.0,
            "consumedUnits": 0.0,
            "surplusUnits": 0.0,
            "deficitUnits": 0.0,
            "netBalance": 0.0,
        }
        assert empty_bal["monthlyHistory"] == []


def test_database_rollback_on_failed_energy_write(
    isolated_app, db_session: Session, monkeypatch
):
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")

        rollback_called = {"count": 0}
        orig_rollback = db_session.rollback

        def _spy_rollback():
            rollback_called["count"] += 1
            orig_rollback()

        def _failing_commit():
            raise IntegrityError("INSERT", {}, Exception("simulated DB constraint failure"))

        monkeypatch.setattr(db_session, "rollback", _spy_rollback)
        monkeypatch.setattr(db_session, "commit", _failing_commit)

        err_resp = admin.post(
            "/api/generation",
            headers=headers,
            json={"meterId": 1, "generationDate": "2026-02-05", "unitsGenerated": 10.0},
        )
        assert err_resp.status_code == 400
        assert rollback_called["count"] >= 1
