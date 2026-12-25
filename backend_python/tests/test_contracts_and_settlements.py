"""Isolated tests for Phase 7 P2P Contracts and Monthly Settlements APIs."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
import threading

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models.contract import P2PContract
from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.settlement import MonthlySettlement
from app.models.user import UserAccount
from app.schemas.settlement import SettlementCreate
from app.services.settlement_service import create_settlement as service_create_settlement
from app.utils.exceptions import BadRequestError
from app.utils.security import hash_password
from tests.conftest import _TEST_SCHEMA_DDL


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"X-XSRF-TOKEN": resp.json()["data"]["csrfToken"]}


def test_contracts_crud_validation_and_seller_eligibility(
    isolated_app, db_session: Session
):
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")

        # List contracts with pagination & status/date filters
        list_resp = admin.get("/api/contracts", params={"page": 1, "limit": 10})
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert body["pagination"]["total"] == 1
        c1 = body["data"][0]
        assert set(c1.keys()) == {
            "ContractID",
            "SellerHouseID",
            "BuyerHouseID",
            "ContractDate",
            "UnitsAgreed",
            "PricePerUnit",
            "ContractStatus",
            "SellerOwnerName",
            "BuyerOwnerName",
            "SettledUnits",
            "RemainingUnits",
            "TotalContractValue",
        }
        assert c1["SettledUnits"] == 8.0
        assert c1["RemainingUnits"] == 2.0
        assert c1["TotalContractValue"] == 50.0

        assert len(admin.get("/api/contracts", params={"status": "ACTIVE"}).json()["data"]) == 1
        assert len(admin.get("/api/contracts", params={"status": "COMPLETED"}).json()["data"]) == 0
        assert admin.get("/api/contracts", params={"status": "PAID"}).status_code == 400
        assert admin.get("/api/contracts", params={"status": "INVALID"}).status_code == 400
        assert (
            admin.get(
                "/api/contracts",
                params={"startDate": "2026-02-05", "endDate": "2026-02-01"},
            ).status_code
            == 400
        )

        # Eligible sellers & participants exclude CONSUMER houses (#2, #4)
        sellers_resp = admin.get("/api/contracts/eligible-sellers").json()["data"]
        seller_ids = {s["houseId"] for s in sellers_resp["sellers"]}
        assert seller_ids == {1, 3, 5}

        parts_resp = admin.get("/api/contracts/participants").json()["data"]
        assert {s["houseId"] for s in parts_resp["eligibleSellers"]} == {1, 3, 5}
        assert {b["houseId"] for b in parts_resp["potentialBuyers"]} == {1, 2, 3, 4, 5}

        # Reject same seller and buyer
        assert (
            admin.post(
                "/api/contracts",
                headers=headers,
                json={
                    "sellerHouseId": 1,
                    "buyerHouseId": 1,
                    "contractDate": "2026-02-05",
                    "unitsAgreed": 5.0,
                    "pricePerUnit": 5.0,
                },
            ).status_code
            == 400
        )

        # Reject CONSUMER household (#2) as seller
        ineligible = admin.post(
            "/api/contracts",
            headers=headers,
            json={
                "sellerHouseId": 2,
                "buyerHouseId": 4,
                "contractDate": "2026-02-05",
                "unitsAgreed": 5.0,
                "pricePerUnit": 5.0,
            },
        )
        assert ineligible.status_code == 400
        assert ineligible.json()["error"]["code"] == "INELIGIBLE_SELLER"

        # Reject PROSUMER household without ACTIVE meter
        meter_3 = db_session.execute(
            select(MicrogridMeter).where(MicrogridMeter.HouseID == 3)
        ).scalar_one()
        meter_3.MeterStatus = "MAINTENANCE"
        db_session.commit()

        inactive_meter = admin.post(
            "/api/contracts",
            headers=headers,
            json={
                "sellerHouseId": 3,
                "buyerHouseId": 4,
                "contractDate": "2026-02-05",
                "unitsAgreed": 5.0,
                "pricePerUnit": 5.0,
            },
        )
        assert inactive_meter.status_code == 400
        assert inactive_meter.json()["error"]["code"] == "SELLER_METER_INACTIVE"

        # Also excluded from eligible-sellers once meter is in MAINTENANCE
        seller_ids_after = {
            s["houseId"] for s in admin.get("/api/contracts/eligible-sellers").json()["data"]["sellers"]
        }
        assert 3 not in seller_ids_after

        # Restore Meter #3 to ACTIVE
        meter_3.MeterStatus = "ACTIVE"
        db_session.commit()

        # Reject invalid units, prices, and statuses
        for bad_payload in (
            {
                "sellerHouseId": 1,
                "buyerHouseId": 2,
                "contractDate": "2026-02-05",
                "unitsAgreed": 0,
                "pricePerUnit": 5.0,
            },
            {
                "sellerHouseId": 1,
                "buyerHouseId": 2,
                "contractDate": "2026-02-05",
                "unitsAgreed": 5.0,
                "pricePerUnit": -1.0,
            },
            {
                "sellerHouseId": 1,
                "buyerHouseId": 2,
                "contractDate": "2026-02-05",
                "unitsAgreed": 5.0,
                "pricePerUnit": 5.0,
                "contractStatus": "PENDING",
            },
        ):
            assert (
                admin.post("/api/contracts", headers=headers, json=bad_payload).status_code == 400
            )

        # Create valid contract with BOTH household (#5) selling to #4
        ok_create = admin.post(
            "/api/contracts",
            headers=headers,
            json={
                "sellerHouseId": 5,
                "buyerHouseId": 4,
                "contractDate": "2026-02-05",
                "unitsAgreed": 12.5,
                "pricePerUnit": 4.8,
                "contractStatus": "ACTIVE",
            },
        )
        assert ok_create.status_code == 201
        created = ok_create.json()["data"]
        new_cid = created["ContractID"]
        assert created["SellerOwnerName"] == "Arjun Reddy"
        assert created["BuyerOwnerName"] == "Priya Nair"
        assert created["TotalContractValue"] == 60.0
        assert created["SettledUnits"] == 0.0
        assert created["RemainingUnits"] == 12.5

        # Contract details include associated settlements
        detail_1 = admin.get("/api/contracts/1")
        assert detail_1.status_code == 200
        assert len(detail_1.json()["data"]["settlements"]) == 1
        assert detail_1.json()["data"]["settlements"][0]["SettlementMonth"] == "February 2026"
        assert admin.get("/api/contracts/9999").status_code == 404

        # Contract update re-validates seller eligibility (simulate Meter #5 going INACTIVE)
        meter_5 = db_session.execute(
            select(MicrogridMeter).where(MicrogridMeter.HouseID == 5)
        ).scalar_one()
        meter_5.MeterStatus = "INACTIVE"
        db_session.commit()

        upd_inactive_seller = admin.put(
            f"/api/contracts/{new_cid}",
            headers=headers,
            json={"unitsAgreed": 15.0},
        )
        assert upd_inactive_seller.status_code == 400
        assert upd_inactive_seller.json()["error"]["code"] == "SELLER_METER_INACTIVE"

        # Restore Meter #5 to ACTIVE; changing sellerHouseId to CONSUMER #2 rejected
        meter_5.MeterStatus = "ACTIVE"
        db_session.commit()
        assert (
            admin.put(
                f"/api/contracts/{new_cid}",
                headers=headers,
                json={"sellerHouseId": 2},
            ).status_code
            == 400
        )

        # Updating Contract #1 UnitsAgreed below already-settled 8.00 kWh rejected
        below_settled = admin.put(
            "/api/contracts/1",
            headers=headers,
            json={"unitsAgreed": 7.5},
        )
        assert below_settled.status_code == 400
        assert below_settled.json()["error"]["code"] == "UNITS_BELOW_SETTLED"

        # Valid update -> COMPLETED
        ok_upd = admin.put(
            f"/api/contracts/{new_cid}",
            headers=headers,
            json={"contractStatus": "COMPLETED"},
        )
        assert ok_upd.status_code == 200
        assert ok_upd.json()["data"]["ContractStatus"] == "COMPLETED"

        # Delete Contract #1 cascades its MonthlySettlement (#1)
        assert admin.delete("/api/contracts/1", headers=headers).status_code == 200
        assert (
            db_session.execute(
                select(MonthlySettlement).where(MonthlySettlement.ContractID == 1)
            ).scalar_one_or_none()
            is None
        )


def test_contract_rbac_isolation_and_idor_protection(isolated_app, db_session: Session):
    # Create contract between House #3 and House #4 (unrelated to Rahul #1 and Ananya #2)
    unrelated_contract = P2PContract(
        SellerHouseID=3,
        BuyerHouseID=4,
        ContractDate=date(2026, 2, 3),
        UnitsAgreed=Decimal("10.00"),
        PricePerUnit=Decimal("5.00"),
        ContractStatus="ACTIVE",
    )
    db_session.add(unrelated_contract)
    db_session.commit()
    unrelated_id = unrelated_contract.ContractID

    # Unauthenticated rejected
    with TestClient(isolated_app) as anon:
        assert anon.get("/api/contracts").status_code == 401

    # CONSUMER (#2 Ananya)
    with TestClient(isolated_app) as consumer:
        headers = _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")

        # Sees only contracts involving House #2
        c_list = consumer.get("/api/contracts").json()["data"]
        assert [c["ContractID"] for c in c_list] == [1]

        # IDOR: blocked from viewing or updating unrelated contract
        assert consumer.get(f"/api/contracts/{unrelated_id}").status_code == 403
        assert (
            consumer.put(
                f"/api/contracts/{unrelated_id}",
                headers=headers,
                json={"contractStatus": "CANCELLED"},
            ).status_code
            == 403
        )

        # Cannot create contract for another buyer
        assert (
            consumer.post(
                "/api/contracts",
                headers=headers,
                json={
                    "sellerHouseId": 3,
                    "buyerHouseId": 4,
                    "contractDate": "2026-02-05",
                    "unitsAgreed": 4.0,
                    "pricePerUnit": 5.0,
                },
            ).status_code
            == 403
        )

        # Can create ACTIVE purchase contract for self (#2)
        buy_ok = consumer.post(
            "/api/contracts",
            headers=headers,
            json={
                "sellerHouseId": 3,
                "buyerHouseId": 2,
                "contractDate": "2026-02-05",
                "unitsAgreed": 4.0,
                "pricePerUnit": 5.25,
            },
        )
        assert buy_ok.status_code == 201
        buy_id = buy_ok.json()["data"]["ContractID"]

        # Consumer cannot mark purchase contract COMPLETED (only seller or admin)
        assert (
            consumer.put(
                f"/api/contracts/{buy_id}",
                headers=headers,
                json={"contractStatus": "COMPLETED"},
            ).status_code
            == 403
        )
        # Consumer cannot alter contract terms
        assert (
            consumer.put(
                f"/api/contracts/{buy_id}",
                headers=headers,
                json={"unitsAgreed": 99.0},
            ).status_code
            == 403
        )
        # Consumer CAN cancel their own ACTIVE contract, and cannot re-update once CANCELLED
        assert (
            consumer.put(
                f"/api/contracts/{buy_id}",
                headers=headers,
                json={"contractStatus": "CANCELLED"},
            ).status_code
            == 200
        )
        assert (
            consumer.put(
                f"/api/contracts/{buy_id}",
                headers=headers,
                json={"contractStatus": "CANCELLED"},
            ).status_code
            == 400
        )
        # Consumer cannot delete contracts
        assert consumer.delete(f"/api/contracts/{buy_id}", headers=headers).status_code == 403

    # PROSUMER (#1 Rahul)
    with TestClient(isolated_app) as prosumer:
        headers = _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")

        # Excluded self (#1) from eligibleSellers in participants
        parts = prosumer.get("/api/contracts/participants").json()["data"]
        assert 1 not in {s["houseId"] for s in parts["eligibleSellers"]}

        # Blocked from unrelated contract
        assert prosumer.get(f"/api/contracts/{unrelated_id}").status_code == 403
        assert (
            prosumer.post(
                "/api/contracts",
                headers=headers,
                json={
                    "sellerHouseId": 3,
                    "buyerHouseId": 4,
                    "contractDate": "2026-02-05",
                    "unitsAgreed": 5.0,
                    "pricePerUnit": 5.0,
                },
            ).status_code
            == 403
        )

        # Selling prosumer CAN mark own ACTIVE contract (#1) COMPLETED
        assert (
            prosumer.put(
                "/api/contracts/1",
                headers=headers,
                json={"contractStatus": "COMPLETED"},
            ).status_code
            == 200
        )
        assert prosumer.delete("/api/contracts/1", headers=headers).status_code == 403


def test_settlements_cumulative_limits_failed_transitions_and_decimal_precision(
    isolated_app,
):
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")

        # Contract #1 has 10.00 agreed, Settlement #1 has 8.00 PENDING -> 2.00 remaining
        s_list = admin.get("/api/settlements", params={"page": 1, "limit": 10}).json()
        assert s_list["pagination"]["total"] == 1
        s1 = s_list["data"][0]
        assert set(s1.keys()) == {
            "SettlementID",
            "ContractID",
            "SettlementMonth",
            "UnitsTransferred",
            "SettlementStatus",
            "SellerHouseID",
            "BuyerHouseID",
            "SellerOwnerName",
            "BuyerOwnerName",
            "ContractStatus",
            "UnitsAgreed",
            "PricePerUnit",
            "SettlementValue",
        }
        assert s1["SettlementValue"] == 40.0

        # Filtering by month, status, contractId
        assert len(admin.get("/api/settlements", params={"month": "february"}).json()["data"]) == 1
        assert len(admin.get("/api/settlements", params={"status": "PENDING"}).json()["data"]) == 1
        assert len(admin.get("/api/settlements", params={"contractId": 1}).json()["data"]) == 1
        assert admin.get("/api/settlements", params={"status": "BAD"}).status_code == 400
        assert admin.get("/api/settlements/1").status_code == 200
        assert admin.get("/api/settlements/9999").status_code == 404

        # Reject negative transferred units
        assert (
            admin.post(
                "/api/settlements",
                headers=headers,
                json={
                    "contractId": 1,
                    "settlementMonth": "February 2026",
                    "unitsTransferred": -0.5,
                },
            ).status_code
            == 400
        )

        # Reject exceeding remaining 2.00 kWh and verify details.remainingUnits
        exceed = admin.post(
            "/api/settlements",
            headers=headers,
            json={
                "contractId": 1,
                "settlementMonth": "February 2026",
                "unitsTransferred": 2.01,
                "settlementStatus": "PAID",
            },
        )
        assert exceed.status_code == 400
        assert exceed.json()["error"]["code"] == "SETTLEMENT_LIMIT_EXCEEDED"
        assert exceed.json()["error"]["details"]["remainingUnits"] == 2.0

        # FAILED settlement does NOT count toward cumulative cap (even if > remaining)
        failed_s = admin.post(
            "/api/settlements",
            headers=headers,
            json={
                "contractId": 1,
                "settlementMonth": "February 2026",
                "unitsTransferred": 5.0,
                "settlementStatus": "FAILED",
            },
        )
        assert failed_s.status_code == 201
        failed_id = failed_s.json()["data"]["SettlementID"]

        # Create two small PAID settlements testing Decimal 0.10 + 0.20 = 0.30 precision
        s_a = admin.post(
            "/api/settlements",
            headers=headers,
            json={
                "contractId": 1,
                "settlementMonth": "February 2026",
                "unitsTransferred": "0.10",
                "settlementStatus": "PAID",
            },
        )
        s_b = admin.post(
            "/api/settlements",
            headers=headers,
            json={
                "contractId": 1,
                "settlementMonth": "February 2026",
                "unitsTransferred": "0.20",
                "settlementStatus": "PAID",
            },
        )
        assert s_a.status_code == 201 and s_b.status_code == 201

        # Remaining should now be exactly 1.70 (10.00 - 8.00 - 0.30)
        c1_detail = admin.get("/api/contracts/1").json()["data"]
        assert c1_detail["SettledUnits"] == 8.3
        assert c1_detail["RemainingUnits"] == 1.7

        # Transitioning FAILED (5.00) -> PENDING or PAID must revalidate limit and fail!
        for target_status in ("PENDING", "PAID"):
            reactivate_fail = admin.put(
                f"/api/settlements/{failed_id}",
                headers=headers,
                json={"settlementStatus": target_status},
            )
            assert reactivate_fail.status_code == 400
            assert reactivate_fail.json()["error"]["details"]["remainingUnits"] == 1.7

        # Updating FAILED (5.00 -> 1.70) AND changing status to PAID succeeds!
        reactivate_ok = admin.put(
            f"/api/settlements/{failed_id}",
            headers=headers,
            json={"unitsTransferred": 1.7, "settlementStatus": "PAID"},
        )
        assert reactivate_ok.status_code == 200
        assert admin.get("/api/contracts/1").json()["data"]["RemainingUnits"] == 0.0

        # Updating Settlement #1 (8.00 -> 7.00, excluding itself) succeeds and frees 1.00
        shrink_s1 = admin.put(
            "/api/settlements/1",
            headers=headers,
            json={"unitsTransferred": 7.0, "settlementStatus": "PAID"},
        )
        assert shrink_s1.status_code == 200
        assert admin.get("/api/contracts/1").json()["data"]["RemainingUnits"] == 1.0

        # Marking Settlement #1 as FAILED releases all 7.00 kWh (remaining becomes 8.00)
        fail_s1 = admin.put(
            "/api/settlements/1",
            headers=headers,
            json={"settlementStatus": "FAILED"},
        )
        assert fail_s1.status_code == 200
        assert admin.get("/api/contracts/1").json()["data"]["RemainingUnits"] == 8.0

        # Reject creating settlement on a CANCELLED contract
        cancelled_contract = admin.post(
            "/api/contracts",
            headers=headers,
            json={
                "sellerHouseId": 3,
                "buyerHouseId": 4,
                "contractDate": "2026-02-06",
                "unitsAgreed": 6.0,
                "pricePerUnit": 5.0,
                "contractStatus": "CANCELLED",
            },
        ).json()["data"]
        assert (
            admin.post(
                "/api/settlements",
                headers=headers,
                json={
                    "contractId": cancelled_contract["ContractID"],
                    "settlementMonth": "February 2026",
                    "unitsTransferred": 2.0,
                },
            ).status_code
            == 400
        )


def test_settlement_rbac_idor_and_rollback(isolated_app, db_session: Session, monkeypatch):
    # Add an unrelated contract + settlement (House #3 -> House #4)
    c2 = P2PContract(
        SellerHouseID=3,
        BuyerHouseID=4,
        ContractDate=date(2026, 2, 3),
        UnitsAgreed=Decimal("10.00"),
        PricePerUnit=Decimal("5.00"),
        ContractStatus="ACTIVE",
    )
    db_session.add(c2)
    db_session.flush()
    s2 = MonthlySettlement(
        ContractID=c2.ContractID,
        SettlementMonth="February 2026",
        UnitsTransferred=Decimal("4.00"),
        SettlementStatus="PAID",
    )
    db_session.add(s2)
    db_session.commit()

    # Consumer (#2) sees only own contract's settlements and cannot mutate
    with TestClient(isolated_app) as consumer:
        headers = _login(consumer, "ananya@solargrid.local", "ConsumerPass123!")
        s_list = consumer.get("/api/settlements").json()["data"]
        assert [s["SettlementID"] for s in s_list] == [1]
        assert consumer.get("/api/settlements/1").status_code == 200
        assert consumer.get(f"/api/settlements/{s2.SettlementID}").status_code == 403
        assert (
            consumer.get("/api/settlements", params={"contractId": c2.ContractID}).status_code
            == 403
        )
        assert (
            consumer.post(
                "/api/settlements",
                headers=headers,
                json={
                    "contractId": 1,
                    "settlementMonth": "February 2026",
                    "unitsTransferred": 1.0,
                },
            ).status_code
            == 403
        )
        assert (
            consumer.put(
                "/api/settlements/1",
                headers=headers,
                json={"settlementStatus": "PAID"},
            ).status_code
            == 403
        )

    # Prosumer (#1) also blocked from creating/updating settlements and unrelated reads
    with TestClient(isolated_app) as prosumer:
        headers = _login(prosumer, "rahul@solargrid.local", "ProsumerPass123!")
        assert prosumer.get(f"/api/settlements/{s2.SettlementID}").status_code == 403
        assert (
            prosumer.post(
                "/api/settlements",
                headers=headers,
                json={
                    "contractId": 1,
                    "settlementMonth": "February 2026",
                    "unitsTransferred": 1.0,
                },
            ).status_code
            == 403
        )

    # Rollback on DB failure
    with TestClient(isolated_app) as admin:
        headers = _login(admin, "admin@solargrid.local", "AdminPass123!")
        rollback_spy = {"count": 0}
        orig_rollback = db_session.rollback

        def _spy_rollback():
            rollback_spy["count"] += 1
            orig_rollback()

        def _fail_commit():
            raise IntegrityError("INSERT", {}, Exception("simulated DB failure"))

        monkeypatch.setattr(db_session, "rollback", _spy_rollback)
        monkeypatch.setattr(db_session, "commit", _fail_commit)

        err = admin.post(
            "/api/settlements",
            headers=headers,
            json={
                "contractId": 1,
                "settlementMonth": "February 2026",
                "unitsTransferred": 1.0,
            },
        )
        assert err.status_code == 400
        assert rollback_spy["count"] >= 1


def test_mysql_for_update_compilation_and_concurrent_settlement_validation(tmp_path):
    """Verify MySQL FOR UPDATE SQL emission and serialized concurrent settlement enforcement."""
    # 1. Verify SQLAlchemy emits InnoDB FOR UPDATE clauses on MySQL dialect
    contract_lock_sql = str(
        select(P2PContract)
        .where(P2PContract.ContractID == 1)
        .with_for_update()
        .compile(dialect=mysql.dialect())
    )
    settlement_lock_sql = str(
        select(MonthlySettlement.UnitsTransferred, MonthlySettlement.SettlementStatus)
        .where(MonthlySettlement.ContractID == 1)
        .with_for_update()
        .compile(dialect=mysql.dialect())
    )
    assert "FOR UPDATE" in contract_lock_sql
    assert "FOR UPDATE" in settlement_lock_sql

    # 2. Simulate two simultaneous requests via separate sessions on an isolated temporary SQLite file
    db_file = tmp_path / "concurrent_settlements.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _set_fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    with engine.begin() as conn:
        for ddl in _TEST_SCHEMA_DDL:
            conn.execute(text(ddl))

    SessionFactory = sessionmaker(
        autocommit=False, autoflush=False, expire_on_commit=False, bind=engine
    )
    seed = SessionFactory()
    seed.add_all([
        Household(HouseID=1, OwnerName="Seller", Address="A", Role="PROSUMER"),
        Household(HouseID=2, OwnerName="Buyer", Address="B", Role="CONSUMER"),
        P2PContract(
            ContractID=1,
            SellerHouseID=1,
            BuyerHouseID=2,
            ContractDate=date(2026, 2, 1),
            UnitsAgreed=Decimal("10.00"),
            PricePerUnit=Decimal("5.00"),
            ContractStatus="ACTIVE",
        ),
    ])
    seed.commit()
    seed.close()

    barrier = threading.Barrier(2)

    def _worker() -> str:
        s = SessionFactory()
        try:
            barrier.wait(timeout=5)
            service_create_settlement(
                s,
                SettlementCreate(
                    contractId=1,
                    settlementMonth="February 2026",
                    unitsTransferred=Decimal("6.00"),
                    settlementStatus="PAID",
                ),
            )
            return "CREATED"
        except BadRequestError as exc:
            assert exc.code == "SETTLEMENT_LIMIT_EXCEEDED"
            assert exc.details["remainingUnits"] == 4.0
            return "REJECTED"
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(lambda _: _worker(), range(2)))

    assert results == ["CREATED", "REJECTED"]

    verify_session = SessionFactory()
    rows = verify_session.execute(select(MonthlySettlement)).scalars().all()
    verify_session.close()
    engine.dispose()

    assert len(rows) == 1
    assert rows[0].UnitsTransferred == Decimal("6.00")
