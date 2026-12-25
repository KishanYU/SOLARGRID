"""Isolated tests for Phase 8 Dashboard and Analytics APIs."""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.contract import P2PContract
from app.models.energy import EnergyConsumption, EnergyGeneration
from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.settlement import MonthlySettlement


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"X-XSRF-TOKEN": resp.json()["data"]["csrfToken"]}


def test_dashboard_summary_across_roles_and_empty_db(isolated_app, db_session: Session):
    # Unauthenticated blocked
    with TestClient(isolated_app) as anon:
        for path in (
            "/api/dashboard/summary",
            "/api/dashboard/generation",
            "/api/dashboard/consumption",
            "/api/dashboard/trading",
            "/api/dashboard/recent-activity",
            "/api/dashboard/energy-balance",
        ):
            assert anon.get(path).status_code == 401

    # Add a FAILED settlement on Contract #1 to verify FAILED is excluded from totalUnitsTransferred
    db_session.add(
        MonthlySettlement(
            ContractID=1,
            SettlementMonth="February 2026",
            UnitsTransferred=Decimal("5.00"),
            SettlementStatus="FAILED",
        )
    )
    db_session.commit()

    # ADMIN summary (MICROGRID scope)
    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        res = admin.get("/api/dashboard/summary")
        assert res.status_code == 200
        s = res.json()["data"]
        assert s["scope"] == "MICROGRID"
        assert s["houseId"] is None
        assert s["totalHouseholds"] == 5
        assert s["householdRoles"] == {"PROSUMER": 2, "CONSUMER": 2, "BOTH": 1}
        assert s["totalMeters"] == 5
        assert s["activeMeters"] == 5
        assert s["meterStatuses"] == {"ACTIVE": 5, "INACTIVE": 0, "MAINTENANCE": 0}
        assert s["totalGeneration"] == 35.5
        assert s["totalConsumption"] == 22.0
        assert s["activeContracts"] == 1
        assert s["totalUnitsAgreed"] == 10.0
        # FAILED settlement (5.00) must NOT be in totalUnitsTransferred (only PENDING 8.00)
        assert s["settlementSummary"]["totalUnitsTransferred"] == 8.0
        assert s["settlementSummary"]["byStatus"]["PENDING"] == {"count": 1, "units": 8.0}
        assert s["settlementSummary"]["byStatus"]["FAILED"] == {"count": 1, "units": 5.0}
        assert s["settlementSummary"]["byStatus"]["PAID"] == {"count": 0, "units": 0.0}
        assert s["calculatedPeriodBalance"]["reportingPeriod"]["label"] == "February 2026"
        assert s["calculatedPeriodBalance"]["surplusInPeriod"] == 27.5
        assert s["calculatedPeriodBalance"]["deficitInPeriod"] == 14.0

        # Admin scoped by explicit ?houseId=1
        scoped = admin.get("/api/dashboard/summary", params={"houseId": 1}).json()["data"]
        assert scoped["scope"] == "HOUSEHOLD"
        assert scoped["houseId"] == 1
        assert scoped["totalGeneration"] == 15.5

    # PROSUMER summary (House #1 scope)
    with TestClient(isolated_app) as prosumer:
        _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")
        assert prosumer.get("/api/dashboard/summary", params={"houseId": 2}).status_code == 403
        p_sum = prosumer.get("/api/dashboard/summary").json()["data"]
        assert p_sum["scope"] == "HOUSEHOLD"
        assert p_sum["houseId"] == 1
        assert p_sum["totalHouseholds"] == 1
        assert p_sum["totalGeneration"] == 15.5
        assert p_sum["totalConsumption"] == 8.0
        assert p_sum["calculatedPeriodBalance"]["surplusInPeriod"] == 7.5
        assert p_sum["calculatedPeriodBalance"]["deficitInPeriod"] == 0.0
        assert p_sum["activeContracts"] == 1

    # CONSUMER summary (House #2 scope, zero generation)
    with TestClient(isolated_app) as consumer:
        _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        assert consumer.get("/api/dashboard/summary", params={"houseId": 1}).status_code == 403
        c_sum = consumer.get("/api/dashboard/summary").json()["data"]
        assert c_sum["scope"] == "HOUSEHOLD"
        assert c_sum["houseId"] == 2
        assert c_sum["totalGeneration"] == 0.0
        assert c_sum["totalConsumption"] == 14.0
        assert c_sum["calculatedPeriodBalance"]["generatedInPeriod"] == 0.0
        assert c_sum["calculatedPeriodBalance"]["deficitInPeriod"] == 14.0

    # Empty database behavior (preserve users for auth; clear energy/contracts/settlements)
    db_session.execute(delete(MonthlySettlement))
    db_session.execute(delete(P2PContract))
    db_session.execute(delete(EnergyGeneration))
    db_session.execute(delete(EnergyConsumption))
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        empty = admin.get("/api/dashboard/summary").json()["data"]
        assert empty["totalGeneration"] == 0.0
        assert empty["totalConsumption"] == 0.0
        assert empty["activeContracts"] == 0
        assert empty["totalUnitsAgreed"] == 0.0
        assert empty["settlementSummary"]["totalUnitsTransferred"] == 0.0
        assert empty["calculatedPeriodBalance"]["surplusInPeriod"] == 0.0


def test_dashboard_generation_and_consumption_series(isolated_app, db_session: Session):
    # Add multiple readings on same day for Decimal aggregation check (0.10 + 0.20 = 0.30)
    db_session.add_all([
        EnergyGeneration(MeterID=1, GenerationDate=date(2026, 2, 2), UnitsGenerated=Decimal("0.10")),
        EnergyGeneration(MeterID=1, GenerationDate=date(2026, 2, 2), UnitsGenerated=Decimal("0.20")),
        EnergyConsumption(MeterID=2, ConsumptionDate=date(2026, 2, 2), UnitsConsumed=Decimal("0.00")),
    ])
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        # Invalid date range rejected
        assert (
            admin.get(
                "/api/dashboard/generation",
                params={"startDate": "2026-02-10", "endDate": "2026-02-01"},
            ).status_code
            == 400
        )

        gen = admin.get(
            "/api/dashboard/generation",
            params={"startDate": "2026-02-01", "endDate": "2026-02-02", "houseId": 1},
        ).json()["data"]
        assert gen["daily"] == [
            {"date": "2026-02-01", "totalUnits": 15.5},
            {"date": "2026-02-02", "totalUnits": 0.3},
        ]
        assert gen["totalUnits"] == 15.8

        cons = admin.get(
            "/api/dashboard/consumption",
            params={"startDate": "2026-02-02", "endDate": "2026-02-02", "houseId": 2},
        ).json()["data"]
        assert cons["daily"] == [{"date": "2026-02-02", "totalUnits": 0.0}]
        assert cons["totalUnits"] == 0.0

    # Consumer shared AnalyticsPage safety: /dashboard/generation returns empty for self, 403 on IDOR
    with TestClient(isolated_app) as consumer:
        _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        assert consumer.get("/api/dashboard/generation").json()["data"] == {
            "daily": [],
            "totalUnits": 0.0,
        }
        assert consumer.get("/api/dashboard/generation", params={"houseId": 1}).status_code == 403
        assert consumer.get("/api/dashboard/consumption", params={"houseId": 1}).status_code == 403
        c_cons = consumer.get("/api/dashboard/consumption").json()["data"]
        assert c_cons["totalUnits"] == 14.0

    # Empty dataset
    db_session.execute(delete(EnergyGeneration))
    db_session.execute(delete(EnergyConsumption))
    db_session.commit()
    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        assert admin.get("/api/dashboard/generation").json()["data"] == {
            "daily": [],
            "totalUnits": 0.0,
        }
        assert admin.get("/api/dashboard/consumption").json()["data"] == {
            "daily": [],
            "totalUnits": 0.0,
        }


def test_dashboard_trading_no_double_counting_and_scoping(isolated_app, db_session: Session):
    # Contract #1 (10.00 @ 5.00, ACTIVE) already has Settlement #1 (8.00 PENDING).
    # Add a PAID settlement (2.00) and a FAILED settlement (5.00) on Contract #1,
    # PLUS an unrelated COMPLETED contract (#3 -> #4) and a CANCELLED contract (#5 -> #4).
    db_session.add_all([
        MonthlySettlement(
            ContractID=1,
            SettlementMonth="February 2026",
            UnitsTransferred=Decimal("2.00"),
            SettlementStatus="PAID",
        ),
        MonthlySettlement(
            ContractID=1,
            SettlementMonth="February 2026",
            UnitsTransferred=Decimal("5.00"),
            SettlementStatus="FAILED",
        ),
        P2PContract(
            SellerHouseID=3,
            BuyerHouseID=4,
            ContractDate=date(2026, 2, 2),
            UnitsAgreed=Decimal("12.00"),
            PricePerUnit=Decimal("5.50"),
            ContractStatus="COMPLETED",
        ),
        P2PContract(
            SellerHouseID=5,
            BuyerHouseID=4,
            ContractDate=date(2026, 2, 2),
            UnitsAgreed=Decimal("6.00"),
            PricePerUnit=Decimal("4.50"),
            ContractStatus="CANCELLED",
        ),
    ])
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        tr = admin.get("/api/dashboard/trading").json()["data"]
        by_status = {row["status"]: row for row in tr["contractsByStatus"]}

        # Multiple settlements on Contract #1 MUST NOT multiply ACTIVE contractCount or UnitsAgreed!
        assert by_status["ACTIVE"] == {
            "status": "ACTIVE",
            "contractCount": 1,
            "totalUnitsAgreed": 10.0,
            "totalValue": 50.0,
        }
        assert by_status["COMPLETED"] == {
            "status": "COMPLETED",
            "contractCount": 1,
            "totalUnitsAgreed": 12.0,
            "totalValue": 66.0,
        }
        assert by_status["CANCELLED"] == {
            "status": "CANCELLED",
            "contractCount": 1,
            "totalUnitsAgreed": 6.0,
            "totalValue": 27.0,
        }
        # dailyTrading excludes CANCELLED contract on 2026-02-02 (only 12.00, not 18.00)
        assert tr["dailyTrading"] == [
            {"date": "2026-02-01", "contractCount": 1, "totalUnitsAgreed": 10.0, "totalValue": 50.0},
            {"date": "2026-02-02", "contractCount": 1, "totalUnitsAgreed": 12.0, "totalValue": 66.0},
        ]
        # Settlement summary excludes FAILED (5.00), totals 8.00 + 2.00 = 10.00
        assert tr["settlementSummary"]["totalUnitsTransferred"] == 10.0
        assert tr["settlementSummary"]["byStatus"]["FAILED"] == {"count": 1, "units": 5.0}

    # Prosumer #1 sees only Contract #1 and its settlements, blocked from ?houseId=3
    with TestClient(isolated_app) as prosumer:
        _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")
        assert prosumer.get("/api/dashboard/trading", params={"houseId": 3}).status_code == 403
        p_tr = prosumer.get("/api/dashboard/trading").json()["data"]
        assert len(p_tr["dailyTrading"]) == 1
        assert p_tr["dailyTrading"][0]["totalUnitsAgreed"] == 10.0

    # Empty trading dataset
    db_session.execute(delete(MonthlySettlement))
    db_session.execute(delete(P2PContract))
    db_session.commit()
    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        empty_tr = admin.get("/api/dashboard/trading").json()["data"]
        assert empty_tr["dailyTrading"] == []
        assert empty_tr["settlementSummary"]["totalUnitsTransferred"] == 0.0


def test_dashboard_recent_activity_ordering_dedup_and_isolation(
    isolated_app, db_session: Session
):
    # Add multiple settlements on Contract #1 + an unrelated contract #3 -> #4
    db_session.add_all([
        MonthlySettlement(
            ContractID=1,
            SettlementMonth="February 2026",
            UnitsTransferred=Decimal("2.00"),
            SettlementStatus="PAID",
        ),
        P2PContract(
            SellerHouseID=3,
            BuyerHouseID=4,
            ContractDate=date(2026, 2, 5),
            UnitsAgreed=Decimal("7.00"),
            PricePerUnit=Decimal("5.00"),
            ContractStatus="ACTIVE",
        ),
    ])
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        act = admin.get("/api/dashboard/recent-activity", params={"limit": 6}).json()["data"]
        assert len(act["recentContracts"]) == 2
        # Contract #2 (2026-02-05) ordered before Contract #1 (2026-02-01)
        assert [c["ContractID"] for c in act["recentContracts"]] == [2, 1]
        assert len(act["recentSettlements"]) == 2
        assert len(act["recentGeneration"]) == 2
        assert len(act["recentConsumption"]) == 2
        assert {a["type"] for a in act["activities"]} == {
            "CONTRACT",
            "SETTLEMENT",
            "GENERATION",
            "CONSUMPTION",
        }
        # No duplicate (type, id) entries
        seen_keys = [(a["type"], a["id"]) for a in act["activities"]]
        assert len(seen_keys) == len(set(seen_keys))

    # Consumer #2 isolated to House #2 (no generation, no unrelated #3 -> #4 contract)
    with TestClient(isolated_app) as consumer:
        _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        c_act = consumer.get("/api/dashboard/recent-activity").json()["data"]
        assert [c["ContractID"] for c in c_act["recentContracts"]] == [1]
        assert c_act["recentGeneration"] == []
        assert [x["HouseID"] for x in c_act["recentConsumption"]] == [2]

    # Empty activity feed
    db_session.execute(delete(MonthlySettlement))
    db_session.execute(delete(P2PContract))
    db_session.execute(delete(EnergyGeneration))
    db_session.execute(delete(EnergyConsumption))
    db_session.commit()
    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        empty_act = admin.get("/api/dashboard/recent-activity").json()["data"]
        assert empty_act == {
            "recentContracts": [],
            "recentSettlements": [],
            "recentGeneration": [],
            "recentConsumption": [],
            "activities": [],
        }


def test_dashboard_energy_balance_matches_shared_service_and_prevents_idor(
    isolated_app, db_session: Session
):
    db_session.add_all([
        EnergyGeneration(MeterID=5, GenerationDate=date(2026, 2, 2), UnitsGenerated=Decimal("0.10")),
        EnergyGeneration(MeterID=5, GenerationDate=date(2026, 2, 2), UnitsGenerated=Decimal("0.20")),
    ])
    db_session.commit()

    with TestClient(isolated_app) as admin:
        _login(admin, "admin@solargrid.local", "AdminPass123!")
        dash_bal = admin.get("/api/dashboard/energy-balance").json()["data"]
        gen_bal = admin.get("/api/generation/balance").json()["data"]
        assert dash_bal == gen_bal

        h5 = next(h for h in dash_bal["households"] if h["houseId"] == 5)
        assert h5["generatedUnits"] == 0.3
        assert h5["surplusUnits"] == 0.3

        # Admin filter by houseId & month
        h1_only = admin.get(
            "/api/dashboard/energy-balance",
            params={"houseId": 1, "month": "2026-02"},
        ).json()["data"]
        assert [h["houseId"] for h in h1_only["households"]] == [1]
        assert h1_only["totals"]["surplusUnits"] == 7.5

    with TestClient(isolated_app) as prosumer:
        _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")
        assert (
            prosumer.get("/api/dashboard/energy-balance", params={"houseId": 2}).status_code == 403
        )
        p_bal = prosumer.get("/api/dashboard/energy-balance").json()["data"]
        assert [h["houseId"] for h in p_bal["households"]] == [1]
