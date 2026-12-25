"""Isolated tests for Phase 5 Household and Smart Meter APIs."""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.energy import EnergyConsumption, EnergyGeneration
from app.models.household import Household
from app.models.meter import MicrogridMeter


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    csrf_token = resp.json()["data"]["csrfToken"]
    return {"X-XSRF-TOKEN": csrf_token}


def test_households_crud_search_filter_and_pagination(isolated_app):
    with TestClient(isolated_app) as client:
        headers = _login(client, "admin@solargrid.local", "AdminPass123!")

        # List with pagination
        page1 = client.get("/api/households", params={"page": 1, "limit": 2})
        assert page1.status_code == 200
        body1 = page1.json()
        assert body1["success"] is True
        assert len(body1["data"]) == 2
        assert body1["pagination"] == {
            "page": 1,
            "limit": 2,
            "total": 5,
            "totalPages": 3,
            "hasPrev": False,
            "hasNext": True,
        }
        first = body1["data"][0]
        assert set(first.keys()) == {
            "HouseID",
            "OwnerName",
            "Address",
            "Role",
            "MeterID",
            "MeterNumber",
            "MeterStatus",
        }
        assert first["MeterNumber"] == "MTR1001"
        assert first["MeterStatus"] == "ACTIVE"

        # Filter by role
        prosumers = client.get("/api/households", params={"role": "PROSUMER"})
        assert prosumers.status_code == 200
        assert {h["HouseID"] for h in prosumers.json()["data"]} == {1, 3}

        # Invalid role filter
        assert client.get("/api/households", params={"role": "ADMIN"}).status_code == 400

        # Search by owner name, address, and HouseID
        by_owner = client.get("/api/households", params={"search": "arjun"})
        assert [h["HouseID"] for h in by_owner.json()["data"]] == [5]
        by_addr = client.get("/api/households", params={"search": "Whitefield"})
        assert [h["HouseID"] for h in by_addr.json()["data"]] == [1]
        by_id = client.get("/api/households", params={"search": "#3"})
        assert [h["HouseID"] for h in by_id.json()["data"]] == [3]

        # Create new household (no meter yet -> null meter fields)
        create_resp = client.post(
            "/api/households",
            headers=headers,
            json={
                "ownerName": "Meera Iyer",
                "address": "Indiranagar, Bangalore",
                "role": "BOTH",
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()["data"]
        new_id = created["HouseID"]
        assert created["OwnerName"] == "Meera Iyer"
        assert created["Role"] == "BOTH"
        assert created["MeterID"] is None
        assert created["MeterNumber"] is None
        assert created["MeterStatus"] is None

        # Invalid role rejected
        bad_role = client.post(
            "/api/households",
            headers=headers,
            json={"ownerName": "Bad", "address": "Addr", "role": "SUPERUSER"},
        )
        assert bad_role.status_code == 400

        # Get single household + missing 404
        assert client.get(f"/api/households/{new_id}").status_code == 200
        assert client.get("/api/households/9999").status_code == 404

        # Update household
        upd_resp = client.put(
            f"/api/households/{new_id}",
            headers=headers,
            json={
                "ownerName": "Meera Iyer Updated",
                "address": "HSR Layout, Bangalore",
                "role": "PROSUMER",
            },
        )
        assert upd_resp.status_code == 200
        assert upd_resp.json()["data"]["OwnerName"] == "Meera Iyer Updated"
        assert upd_resp.json()["data"]["Role"] == "PROSUMER"

        # Update missing household -> 404
        assert (
            client.put(
                "/api/households/9999",
                headers=headers,
                json={"ownerName": "Nope"},
            ).status_code
            == 404
        )

        # Delete unreferenced household succeeds
        del_resp = client.delete(f"/api/households/{new_id}", headers=headers)
        assert del_resp.status_code == 200
        assert client.get(f"/api/households/{new_id}").status_code == 404
        assert client.delete("/api/households/9999", headers=headers).status_code == 404


def test_household_deletion_blocked_by_users_and_contracts_and_allows_meter_cascade(
    isolated_app, db_session: Session
):
    with TestClient(isolated_app) as client:
        headers = _login(client, "admin@solargrid.local", "AdminPass123!")

        # House #1 has UserAccount + P2PContract
        block_both = client.delete("/api/households/1", headers=headers)
        assert block_both.status_code == 409
        assert block_both.json()["error"]["code"] == "HOUSEHOLD_IN_USE"
        assert block_both.json()["error"]["details"]["userCount"] >= 1
        assert block_both.json()["error"]["details"]["contractCount"] >= 1

        # House #4 has UserAccount only (no contracts)
        block_user = client.delete("/api/households/4", headers=headers)
        assert block_user.status_code == 409
        assert block_user.json()["error"]["details"]["userCount"] == 1

        # House #3 has Meter #3 & EnergyGeneration, NO UserAccount and NO P2PContract -> deletes & cascades meter
        del_h3 = client.delete("/api/households/3", headers=headers)
        assert del_h3.status_code == 200
        assert db_session.execute(select(Household).where(Household.HouseID == 3)).scalar_one_or_none() is None
        assert db_session.execute(select(MicrogridMeter).where(MicrogridMeter.HouseID == 3)).scalar_one_or_none() is None


def test_meters_crud_validation_nullable_house_and_cascade(
    isolated_app, db_session: Session
):
    with TestClient(isolated_app) as client:
        headers = _login(client, "admin@solargrid.local", "AdminPass123!")

        # List meters with pagination, search, status filter
        res = client.get("/api/meters", params={"page": 1, "limit": 2})
        assert res.status_code == 200
        assert res.json()["pagination"]["total"] == 5
        first_meter = res.json()["data"][0]
        assert set(first_meter.keys()) == {
            "MeterID",
            "HouseID",
            "MeterNumber",
            "InstallationDate",
            "MeterStatus",
            "OwnerName",
            "HouseholdRole",
        }
        assert first_meter["OwnerName"] == "Rahul Sharma"
        assert first_meter["HouseholdRole"] == "PROSUMER"

        assert len(client.get("/api/meters", params={"search": "MTR1002"}).json()["data"]) == 1
        assert len(client.get("/api/meters", params={"search": "Arjun"}).json()["data"]) == 1
        assert len(client.get("/api/meters", params={"status": "ACTIVE"}).json()["data"]) == 5
        assert client.get("/api/meters", params={"status": "BROKEN"}).status_code == 400

        # Create unassigned household first for meter testing
        hh_resp = client.post(
            "/api/households",
            headers=headers,
            json={"ownerName": "Vikram", "address": "Jayanagar", "role": "PROSUMER"},
        )
        new_house_id = hh_resp.json()["data"]["HouseID"]

        # Duplicate MeterNumber rejected (409)
        dup_num = client.post(
            "/api/meters",
            headers=headers,
            json={
                "houseId": new_house_id,
                "meterNumber": "mtr1001",
                "installationDate": "2026-02-10",
                "meterStatus": "ACTIVE",
            },
        )
        assert dup_num.status_code == 409
        assert dup_num.json()["error"]["code"] == "DUPLICATE_METER_NUMBER"

        # Duplicate HouseID assignment rejected (1:1 rule -> 409)
        dup_house = client.post(
            "/api/meters",
            headers=headers,
            json={
                "houseId": 1,
                "meterNumber": "MTR9001",
                "installationDate": "2026-02-10",
                "meterStatus": "ACTIVE",
            },
        )
        assert dup_house.status_code == 409
        assert dup_house.json()["error"]["code"] == "HOUSEHOLD_METER_EXISTS"

        # Missing household rejected (404)
        missing_hh = client.post(
            "/api/meters",
            headers=headers,
            json={
                "houseId": 9999,
                "meterNumber": "MTR9002",
                "installationDate": "2026-02-10",
            },
        )
        assert missing_hh.status_code == 404

        # Invalid meter status rejected (400)
        bad_status = client.post(
            "/api/meters",
            headers=headers,
            json={
                "houseId": new_house_id,
                "meterNumber": "MTR9003",
                "installationDate": "2026-02-10",
                "meterStatus": "FAULTY",
            },
        )
        assert bad_status.status_code == 400

        # Nullable HouseID allowed on creation
        unassigned_resp = client.post(
            "/api/meters",
            headers=headers,
            json={
                "houseId": None,
                "meterNumber": "MTR9010",
                "installationDate": "2026-02-10",
                "meterStatus": "MAINTENANCE",
            },
        )
        assert unassigned_resp.status_code == 201
        unassigned_meter = unassigned_resp.json()["data"]
        assert unassigned_meter["HouseID"] is None
        assert unassigned_meter["OwnerName"] is None
        assert unassigned_meter["HouseholdRole"] is None
        assert unassigned_meter["MeterStatus"] == "MAINTENANCE"

        meter_id = unassigned_meter["MeterID"]

        # Update meter to assign to new_house_id
        assign_resp = client.put(
            f"/api/meters/{meter_id}",
            headers=headers,
            json={
                "houseId": new_house_id,
                "meterNumber": "MTR9010-A",
                "installationDate": "2026-02-11",
                "meterStatus": "ACTIVE",
            },
        )
        assert assign_resp.status_code == 200
        assert assign_resp.json()["data"]["HouseID"] == new_house_id
        assert assign_resp.json()["data"]["OwnerName"] == "Vikram"

        # Update meter back to nullable HouseID = None
        unassign_resp = client.put(
            f"/api/meters/{meter_id}",
            headers=headers,
            json={"houseId": None},
        )
        assert unassign_resp.status_code == 200
        assert unassign_resp.json()["data"]["HouseID"] is None
        assert unassign_resp.json()["data"]["OwnerName"] is None

        # Update conflict checks (duplicate MeterNumber & duplicate HouseID) and missing 404
        assert (
            client.put(
                f"/api/meters/{meter_id}",
                headers=headers,
                json={"meterNumber": "MTR1002"},
            ).status_code
            == 409
        )
        assert (
            client.put(
                f"/api/meters/{meter_id}",
                headers=headers,
                json={"houseId": 2},
            ).status_code
            == 409
        )
        assert (
            client.put(
                "/api/meters/9999",
                headers=headers,
                json={"meterStatus": "INACTIVE"},
            ).status_code
            == 404
        )
        assert client.delete("/api/meters/9999", headers=headers).status_code == 404

        # Delete meter #1 -> cascades generation and consumption rows
        assert client.delete("/api/meters/1", headers=headers).status_code == 200
        assert db_session.execute(select(EnergyGeneration).where(EnergyGeneration.MeterID == 1)).scalar_one_or_none() is None
        assert db_session.execute(select(EnergyConsumption).where(EnergyConsumption.MeterID == 1)).scalar_one_or_none() is None
        assert client.get("/api/meters/1").status_code == 404


def test_household_and_meter_authorization_and_scoping(isolated_app):
    # Unauthenticated requests rejected with 401
    with TestClient(isolated_app) as anon:
        assert anon.get("/api/households").status_code == 401
        assert anon.get("/api/meters").status_code == 401

    # PROSUMER (House #1, Meter #1)
    with TestClient(isolated_app) as prosumer:
        headers = _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")

        # Reads scoped to own household and own meter
        hh_list = prosumer.get("/api/households")
        assert hh_list.status_code == 200
        assert [h["HouseID"] for h in hh_list.json()["data"]] == [1]

        assert prosumer.get("/api/households/1").status_code == 200
        assert prosumer.get("/api/households/2").status_code == 403

        m_list = prosumer.get("/api/meters", params={"page": 1, "limit": 100})
        assert m_list.status_code == 200
        assert [m["MeterID"] for m in m_list.json()["data"]] == [1]

        assert prosumer.get("/api/meters/1").status_code == 200
        assert prosumer.get("/api/meters/2").status_code == 403

        # Write operations blocked with 403
        assert (
            prosumer.post(
                "/api/households",
                headers=headers,
                json={"ownerName": "X", "address": "Y", "role": "CONSUMER"},
            ).status_code
            == 403
        )
        assert (
            prosumer.put(
                "/api/households/1",
                headers=headers,
                json={"ownerName": "X"},
            ).status_code
            == 403
        )
        assert prosumer.delete("/api/households/1", headers=headers).status_code == 403
        assert (
            prosumer.post(
                "/api/meters",
                headers=headers,
                json={
                    "houseId": 1,
                    "meterNumber": "MTR9999",
                    "installationDate": "2026-02-10",
                },
            ).status_code
            == 403
        )
        assert (
            prosumer.put(
                "/api/meters/1",
                headers=headers,
                json={"meterStatus": "INACTIVE"},
            ).status_code
            == 403
        )
        assert prosumer.delete("/api/meters/1", headers=headers).status_code == 403

    # CONSUMER (House #2, Meter #2)
    with TestClient(isolated_app) as consumer:
        headers = _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        m_list = consumer.get("/api/meters")
        assert m_list.status_code == 200
        assert [m["MeterID"] for m in m_list.json()["data"]] == [2]
        assert consumer.get("/api/meters/1").status_code == 403
        assert (
            consumer.post(
                "/api/meters",
                headers=headers,
                json={
                    "houseId": 2,
                    "meterNumber": "MTR8888",
                    "installationDate": "2026-02-10",
                },
            ).status_code
            == 403
        )
