"""Isolated tests for SQLAlchemy 2.0 ORM models and Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from decimal import Decimal
import json

import pytest
from pydantic import ValidationError
from sqlalchemy import TIMESTAMP, CheckConstraint, Date, Enum as SAEnum, Integer, Numeric, String, UniqueConstraint, inspect

from app.database import Base
from app.models import (
    EnergyConsumption,
    EnergyGeneration,
    Household,
    MicrogridMeter,
    MonthlySettlement,
    P2PContract,
    UserAccount,
)
from app.schemas import (
    ContractCreate,
    ContractDetailResponse,
    ContractResponse,
    ContractUpdate,
    EnergyConsumptionCreate,
    EnergyConsumptionResponse,
    EnergyConsumptionUpdate,
    EnergyGenerationCreate,
    EnergyGenerationResponse,
    EnergyGenerationUpdate,
    HouseholdCreate,
    HouseholdResponse,
    HouseholdUpdate,
    LoginRequest,
    MeterCreate,
    MeterResponse,
    MeterUpdate,
    SettlementCreate,
    SettlementResponse,
    SettlementUpdate,
    UserCreate,
    UserHouseholdSummary,
    UserMeterSummary,
    UserResponse,
    UserStatusUpdate,
    UserUpdate,
)


def _constraint_names(table, cls):
    return {c.name for c in table.constraints if isinstance(c, cls)}


def _fk_map(table):
    return {fk.name: fk for fk in table.foreign_keys}


def test_all_seven_tables_registered_in_metadata():
    expected_tables = {
        "household",
        "microgrid_meter",
        "energy_generation",
        "energy_consumption",
        "p2p_contract",
        "monthly_settlement",
        "user_account",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables


def test_no_database_enum_types_used():
    for table in Base.metadata.tables.values():
        for col in table.columns:
            assert not isinstance(col.type, SAEnum), f"{table.name}.{col.name} must not use SQL ENUM"


def test_household_model_schema():
    table = Household.__table__
    assert table.name == "household"
    assert list(table.columns.keys()) == ["HouseID", "OwnerName", "Address", "Role"]
    assert isinstance(table.c.HouseID.type, Integer)
    assert table.c.HouseID.primary_key is True
    assert isinstance(table.c.OwnerName.type, String) and table.c.OwnerName.type.length == 100
    assert table.c.OwnerName.nullable is False
    assert isinstance(table.c.Address.type, String) and table.c.Address.type.length == 200
    assert table.c.Address.nullable is False
    assert isinstance(table.c.Role.type, String) and table.c.Role.type.length == 20
    assert table.c.Role.nullable is False
    assert "household_chk_1" in _constraint_names(table, CheckConstraint)


def test_microgrid_meter_model_schema():
    table = MicrogridMeter.__table__
    assert table.name == "microgrid_meter"
    assert list(table.columns.keys()) == [
        "MeterID",
        "HouseID",
        "MeterNumber",
        "InstallationDate",
        "MeterStatus",
    ]
    assert table.c.MeterID.primary_key is True
    assert table.c.HouseID.nullable is True
    assert isinstance(table.c.MeterNumber.type, String) and table.c.MeterNumber.type.length == 30
    assert table.c.MeterNumber.nullable is False
    assert isinstance(table.c.InstallationDate.type, Date)
    assert table.c.InstallationDate.nullable is False
    assert isinstance(table.c.MeterStatus.type, String) and table.c.MeterStatus.type.length == 20
    assert table.c.MeterStatus.nullable is True
    assert "'ACTIVE'" in str(table.c.MeterStatus.server_default.arg)

    uniques = _constraint_names(table, UniqueConstraint)
    assert {"MeterNumber", "UQ_METER_HOUSEHOLD"}.issubset(uniques)
    assert "microgrid_meter_chk_1" in _constraint_names(table, CheckConstraint)

    fks = _fk_map(table)
    assert fks["FK_METER_HOUSEHOLD"].column.table.name == "household"
    assert fks["FK_METER_HOUSEHOLD"].column.name == "HouseID"
    assert fks["FK_METER_HOUSEHOLD"].ondelete == "CASCADE"


def test_energy_models_schema():
    gen = EnergyGeneration.__table__
    assert gen.name == "energy_generation"
    assert list(gen.columns.keys()) == [
        "GenerationID",
        "MeterID",
        "GenerationDate",
        "UnitsGenerated",
    ]
    assert gen.c.GenerationID.primary_key is True
    assert gen.c.MeterID.nullable is True
    assert isinstance(gen.c.GenerationDate.type, Date) and gen.c.GenerationDate.nullable is False
    assert isinstance(gen.c.UnitsGenerated.type, Numeric)
    assert (gen.c.UnitsGenerated.type.precision, gen.c.UnitsGenerated.type.scale) == (10, 2)
    assert gen.c.UnitsGenerated.nullable is False
    assert "energy_generation_chk_1" in _constraint_names(gen, CheckConstraint)
    gen_fks = _fk_map(gen)
    assert gen_fks["FK_GENERATION_METER"].column.table.name == "microgrid_meter"
    assert gen_fks["FK_GENERATION_METER"].ondelete == "CASCADE"

    cons = EnergyConsumption.__table__
    assert cons.name == "energy_consumption"
    assert list(cons.columns.keys()) == [
        "ConsumptionID",
        "MeterID",
        "ConsumptionDate",
        "UnitsConsumed",
    ]
    assert cons.c.ConsumptionID.primary_key is True
    assert cons.c.MeterID.nullable is True
    assert isinstance(cons.c.ConsumptionDate.type, Date) and cons.c.ConsumptionDate.nullable is False
    assert isinstance(cons.c.UnitsConsumed.type, Numeric)
    assert (cons.c.UnitsConsumed.type.precision, cons.c.UnitsConsumed.type.scale) == (10, 2)
    assert cons.c.UnitsConsumed.nullable is False
    assert "energy_consumption_chk_1" in _constraint_names(cons, CheckConstraint)
    cons_fks = _fk_map(cons)
    assert cons_fks["FK_CONSUMPTION_METER"].column.table.name == "microgrid_meter"
    assert cons_fks["FK_CONSUMPTION_METER"].ondelete == "CASCADE"


def test_p2p_contract_model_schema():
    table = P2PContract.__table__
    assert table.name == "p2p_contract"
    assert list(table.columns.keys()) == [
        "ContractID",
        "SellerHouseID",
        "BuyerHouseID",
        "ContractDate",
        "UnitsAgreed",
        "PricePerUnit",
        "ContractStatus",
    ]
    assert table.c.ContractID.primary_key is True
    assert table.c.SellerHouseID.nullable is True
    assert table.c.BuyerHouseID.nullable is True
    assert isinstance(table.c.ContractDate.type, Date) and table.c.ContractDate.nullable is False
    assert (table.c.UnitsAgreed.type.precision, table.c.UnitsAgreed.type.scale) == (10, 2)
    assert (table.c.PricePerUnit.type.precision, table.c.PricePerUnit.type.scale) == (10, 2)
    assert isinstance(table.c.ContractStatus.type, String) and table.c.ContractStatus.type.length == 20
    assert table.c.ContractStatus.nullable is True
    assert "'ACTIVE'" in str(table.c.ContractStatus.server_default.arg)

    fks = _fk_map(table)
    assert fks["FK_CONTRACT_SELLER"].ondelete == "RESTRICT"
    assert fks["FK_CONTRACT_BUYER"].ondelete == "RESTRICT"

    checks = _constraint_names(table, CheckConstraint)
    assert {
        "CHK_DIFFERENT_HOUSES",
        "p2p_contract_chk_1",
        "p2p_contract_chk_2",
        "p2p_contract_chk_3",
    }.issubset(checks)


def test_monthly_settlement_model_schema():
    table = MonthlySettlement.__table__
    assert table.name == "monthly_settlement"
    assert list(table.columns.keys()) == [
        "SettlementID",
        "ContractID",
        "SettlementMonth",
        "UnitsTransferred",
        "SettlementStatus",
    ]
    assert table.c.SettlementID.primary_key is True
    assert table.c.ContractID.nullable is True
    assert isinstance(table.c.SettlementMonth.type, String) and table.c.SettlementMonth.type.length == 20
    assert table.c.SettlementMonth.nullable is False
    assert (table.c.UnitsTransferred.type.precision, table.c.UnitsTransferred.type.scale) == (10, 2)
    assert table.c.UnitsTransferred.nullable is False
    assert isinstance(table.c.SettlementStatus.type, String) and table.c.SettlementStatus.type.length == 20
    assert table.c.SettlementStatus.nullable is True
    assert "'PENDING'" in str(table.c.SettlementStatus.server_default.arg)

    fks = _fk_map(table)
    assert fks["FK_SETTLEMENT_CONTRACT"].column.table.name == "p2p_contract"
    assert fks["FK_SETTLEMENT_CONTRACT"].ondelete == "CASCADE"
    assert {"monthly_settlement_chk_1", "monthly_settlement_chk_2"}.issubset(
        _constraint_names(table, CheckConstraint)
    )


def test_user_account_model_schema():
    table = UserAccount.__table__
    assert table.name == "user_account"
    assert list(table.columns.keys()) == [
        "UserID",
        "HouseID",
        "Name",
        "Email",
        "PasswordHash",
        "UserRole",
        "AccountStatus",
        "CreatedAt",
    ]
    assert table.c.UserID.primary_key is True
    assert table.c.HouseID.nullable is True
    assert isinstance(table.c.Name.type, String) and table.c.Name.type.length == 100
    assert isinstance(table.c.Email.type, String) and table.c.Email.type.length == 150
    assert isinstance(table.c.PasswordHash.type, String) and table.c.PasswordHash.type.length == 255
    assert isinstance(table.c.UserRole.type, String) and table.c.UserRole.type.length == 20
    assert isinstance(table.c.AccountStatus.type, String) and table.c.AccountStatus.type.length == 20
    assert table.c.AccountStatus.nullable is True
    assert "'ACTIVE'" in str(table.c.AccountStatus.server_default.arg)
    assert isinstance(table.c.CreatedAt.type, TIMESTAMP)
    assert table.c.CreatedAt.nullable is True
    assert "CURRENT_TIMESTAMP" in str(table.c.CreatedAt.server_default.arg).upper()

    assert "Email" in _constraint_names(table, UniqueConstraint)
    assert {"CHK_ACCOUNT_STATUS", "CHK_USER_ROLE"}.issubset(
        _constraint_names(table, CheckConstraint)
    )
    fks = _fk_map(table)
    assert fks["FK_USER_HOUSEHOLD"].column.table.name == "household"
    assert fks["FK_USER_HOUSEHOLD"].ondelete == "RESTRICT"


def test_relationships_and_passive_delete_guards():
    hh_rels = inspect(Household).relationships
    assert set(hh_rels.keys()) == {"meter", "users", "selling_contracts", "buying_contracts"}
    assert hh_rels["meter"].uselist is False
    assert hh_rels["meter"].passive_deletes is True
    assert "delete" not in hh_rels["meter"].cascade
    assert hh_rels["users"].passive_deletes == "all"
    assert hh_rels["selling_contracts"].passive_deletes == "all"
    assert hh_rels["buying_contracts"].passive_deletes == "all"

    meter_rels = inspect(MicrogridMeter).relationships
    assert set(meter_rels.keys()) == {"household", "generations", "consumptions"}
    assert meter_rels["generations"].passive_deletes is True
    assert meter_rels["consumptions"].passive_deletes is True

    contract_rels = inspect(P2PContract).relationships
    assert set(contract_rels.keys()) == {"seller_household", "buyer_household", "settlements"}
    assert contract_rels["settlements"].passive_deletes is True

    assert "contract" in inspect(MonthlySettlement).relationships
    assert "household" in inspect(UserAccount).relationships


def test_household_and_meter_pydantic_validation():
    hh = HouseholdCreate(ownerName="  Rahul Sharma ", address=" Whitefield ", role="prosumer")
    assert hh.ownerName == "Rahul Sharma"
    assert hh.address == "Whitefield"
    assert hh.role == "PROSUMER"

    with pytest.raises(ValidationError):
        HouseholdCreate(ownerName="Rahul", address="Addr", role="ADMIN")

    with pytest.raises(ValidationError):
        HouseholdCreate(ownerName="   ", address="Addr", role="CONSUMER")

    with pytest.raises(ValidationError):
        HouseholdUpdate()

    meter = MeterCreate(
        houseId=1,
        meterNumber=" MTR1001 ",
        installationDate="2026-01-10",
        meterStatus="maintenance",
    )
    assert meter.meterNumber == "MTR1001"
    assert meter.installationDate == date(2026, 1, 10)
    assert meter.meterStatus == "MAINTENANCE"

    meter_nullable = MeterCreate(
        houseId=None,
        meterNumber="MTR9999",
        installationDate=date(2026, 1, 15),
    )
    assert meter_nullable.houseId is None
    assert meter_nullable.meterStatus == "ACTIVE"

    with pytest.raises(ValidationError):
        MeterCreate(houseId=1, meterNumber="MTR1", installationDate="2026-02-30")

    with pytest.raises(ValidationError):
        MeterCreate(houseId=1, meterNumber="MTR1", installationDate=123456)

    with pytest.raises(ValidationError):
        MeterUpdate(meterStatus="BROKEN")


def test_energy_generation_and_consumption_schemas():
    gen = EnergyGenerationCreate(meterId=1, generationDate="2026-02-01", unitsGenerated="15.5")
    assert gen.unitsGenerated == Decimal("15.50")

    gen_zero = EnergyGenerationCreate(meterId=None, generationDate=date(2026, 2, 1), unitsGenerated=0)
    assert gen_zero.unitsGenerated == Decimal("0.00")

    with pytest.raises(ValidationError):
        EnergyGenerationCreate(meterId=1, generationDate="2026-02-01", unitsGenerated="-0.01")

    with pytest.raises(ValidationError):
        EnergyGenerationCreate(meterId=1, generationDate="2026-02-01", unitsGenerated="10.123")

    with pytest.raises(ValidationError):
        EnergyConsumptionCreate(meterId=1, consumptionDate="2026-02-01", unitsConsumed=-5)

    with pytest.raises(ValidationError):
        EnergyConsumptionUpdate()

    orm_gen = EnergyGeneration(
        GenerationID=1,
        MeterID=1,
        GenerationDate=date(2026, 2, 1),
        UnitsGenerated=Decimal("15.50"),
    )
    gen_resp = EnergyGenerationResponse.model_validate(orm_gen)
    assert json.loads(gen_resp.model_dump_json())["UnitsGenerated"] == 15.5

    orm_cons = EnergyConsumption(
        ConsumptionID=2,
        MeterID=2,
        ConsumptionDate=date(2026, 2, 1),
        UnitsConsumed=Decimal("14.00"),
    )
    cons_resp = EnergyConsumptionResponse.model_validate(orm_cons)
    assert cons_resp.UnitsConsumed == Decimal("14.00")


def test_contract_and_settlement_schemas():
    contract = ContractCreate(
        sellerHouseId=1,
        buyerHouseId=2,
        contractDate="2026-02-01",
        unitsAgreed="10.5",
        pricePerUnit="5",
        contractStatus="active",
    )
    assert contract.unitsAgreed == Decimal("10.50")
    assert contract.pricePerUnit == Decimal("5.00")

    with pytest.raises(ValidationError):
        ContractCreate(
            sellerHouseId=1,
            buyerHouseId=1,
            contractDate="2026-02-01",
            unitsAgreed="10.00",
            pricePerUnit="5.00",
        )

    for invalid_val in ("0", "0.00", "-2.50"):
        with pytest.raises(ValidationError):
            ContractCreate(
                sellerHouseId=1,
                buyerHouseId=2,
                contractDate="2026-02-01",
                unitsAgreed=invalid_val,
                pricePerUnit="5.00",
            )
        with pytest.raises(ValidationError):
            ContractCreate(
                sellerHouseId=1,
                buyerHouseId=2,
                contractDate="2026-02-01",
                unitsAgreed="5.00",
                pricePerUnit=invalid_val,
            )

    with pytest.raises(ValidationError):
        ContractUpdate(sellerHouseId=3, buyerHouseId=3)

    with pytest.raises(ValidationError):
        ContractCreate(
            sellerHouseId=1,
            buyerHouseId=2,
            contractDate="2026-02-01",
            unitsAgreed="5.00",
            pricePerUnit="5.00",
            contractStatus="PENDING",
        )

    sett = SettlementCreate(
        contractId=1,
        settlementMonth=" February 2026 ",
        unitsTransferred="0.00",
        settlementStatus="paid",
    )
    assert sett.settlementMonth == "February 2026"
    assert sett.settlementStatus == "PAID"

    with pytest.raises(ValidationError):
        SettlementCreate(
            contractId=1,
            settlementMonth="February 2026",
            unitsTransferred="-1.00",
        )

    with pytest.raises(ValidationError):
        SettlementUpdate(settlementStatus="CANCELLED")


def test_user_account_schemas_and_password_hash_exclusion():
    admin_create = UserCreate(
        name="Grid Admin",
        email=" ADMIN@SOLARGRID.LOCAL ",
        password="StrongPassword123",
        userRole="admin",
        houseId=None,
    )
    assert admin_create.email == "admin@solargrid.local"
    assert admin_create.userRole == "ADMIN"
    assert admin_create.houseId is None

    with pytest.raises(ValidationError):
        UserCreate(
            name="Bad Admin",
            email="bad@solargrid.local",
            password="StrongPassword123",
            userRole="ADMIN",
            houseId=1,
        )

    for role in ("PROSUMER", "CONSUMER"):
        with pytest.raises(ValidationError):
            UserCreate(
                name="Missing House",
                email="user@solargrid.local",
                password="StrongPassword123",
                userRole=role,
                houseId=None,
            )

    with pytest.raises(ValidationError):
        UserCreate(
            name="Short Password",
            email="user@solargrid.local",
            password="short",
            userRole="PROSUMER",
            houseId=1,
        )

    with pytest.raises(ValidationError):
        UserStatusUpdate(accountStatus="SUSPENDED")

    with pytest.raises(ValidationError):
        UserUpdate(userRole="ADMIN", houseId=2)

    login = LoginRequest(email="USER@SolarGrid.Local", password="secret")
    assert login.email == "user@solargrid.local"

    for bad_email in ("not-an-email", "user@localhost", "a..b@solargrid.local", "a b@solargrid.local"):
        with pytest.raises(ValidationError):
            LoginRequest(email=bad_email, password="secret")

    # ORM -> UserResponse must never leak PasswordHash
    secret_hash = "$2b$12$superSecretBcryptHashNeverExposeInResponse"
    orm_house = Household(
        HouseID=1,
        OwnerName="Rahul Sharma",
        Address="Whitefield, Bangalore",
        Role="PROSUMER",
    )
    orm_meter = MicrogridMeter(
        MeterID=1,
        HouseID=1,
        MeterNumber="MTR1001",
        InstallationDate=date(2026, 1, 10),
        MeterStatus="ACTIVE",
    )
    orm_user = UserAccount(
        UserID=7,
        HouseID=1,
        Name="Rahul Sharma",
        Email="rahul@solargrid.local",
        PasswordHash=secret_hash,
        UserRole="PROSUMER",
        AccountStatus="ACTIVE",
        CreatedAt=datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc),
    )
    orm_user.household = orm_house

    resp = UserResponse.model_validate(orm_user)
    resp = resp.model_copy(update={"meter": UserMeterSummary.model_validate(orm_meter)})
    dumped = resp.model_dump()
    dumped_json = resp.model_dump_json()

    assert resp.userId == 7
    assert resp.houseId == 1
    assert resp.household == UserHouseholdSummary(
        houseId=1,
        ownerName="Rahul Sharma",
        address="Whitefield, Bangalore",
        role="PROSUMER",
    )
    assert resp.meter.meterNumber == "MTR1001"
    assert "PasswordHash" not in dumped
    assert "passwordHash" not in dumped
    assert "password" not in dumped
    assert secret_hash not in dumped_json

    # Also ensure ORM serialization works for Household, Meter, Contract, Settlement responses
    hh_resp = HouseholdResponse.model_validate(orm_house)
    assert hh_resp.HouseID == 1
    meter_resp = MeterResponse.model_validate(orm_meter)
    assert meter_resp.MeterNumber == "MTR1001"

    orm_contract = P2PContract(
        ContractID=1,
        SellerHouseID=1,
        BuyerHouseID=2,
        ContractDate=date(2026, 2, 1),
        UnitsAgreed=Decimal("10.00"),
        PricePerUnit=Decimal("5.00"),
        ContractStatus="ACTIVE",
    )
    orm_settlement = MonthlySettlement(
        SettlementID=1,
        ContractID=1,
        SettlementMonth="February 2026",
        UnitsTransferred=Decimal("8.00"),
        SettlementStatus="PENDING",
    )
    c_resp = ContractResponse.model_validate(orm_contract)
    cd_resp = ContractDetailResponse(
        **c_resp.model_dump(),
        settlements=[orm_settlement],
    )
    s_resp = SettlementResponse.model_validate(orm_settlement)
    assert cd_resp.settlements[0].SettlementID == 1
    assert s_resp.UnitsTransferred == Decimal("8.00")


def test_partial_updates_and_nullable_foreign_key_orm_serialization():
    hh_upd = HouseholdUpdate(address=" Koramangala, Bangalore ")
    assert hh_upd.address == "Koramangala, Bangalore"
    assert hh_upd.ownerName is None

    m_upd = MeterUpdate(houseId=None, meterStatus="inactive")
    assert m_upd.houseId is None
    assert m_upd.meterStatus == "INACTIVE"

    u_upd = UserUpdate(name="Updated Name")
    assert u_upd.name == "Updated Name"
    assert u_upd.email is None

    c_upd = ContractUpdate(contractStatus="completed")
    assert c_upd.contractStatus == "COMPLETED"

    s_upd = SettlementUpdate(settlementStatus="paid")
    assert s_upd.settlementStatus == "PAID"

    # Nullable FK ORM instances serialize cleanly without errors
    orphan_meter = MicrogridMeter(
        MeterID=10,
        HouseID=None,
        MeterNumber="MTR9010",
        InstallationDate=date(2026, 2, 1),
        MeterStatus="INACTIVE",
    )
    assert MeterResponse.model_validate(orphan_meter).HouseID is None

    orphan_gen = EnergyGeneration(
        GenerationID=10,
        MeterID=None,
        GenerationDate=date(2026, 2, 1),
        UnitsGenerated=Decimal("0.00"),
    )
    assert EnergyGenerationResponse.model_validate(orphan_gen).MeterID is None

    admin_user = UserAccount(
        UserID=1,
        HouseID=None,
        Name="Admin",
        Email="admin@solargrid.local",
        PasswordHash="hashed",
        UserRole="ADMIN",
        AccountStatus="ACTIVE",
        CreatedAt=None,
    )
    admin_resp = UserResponse.model_validate(admin_user)
    assert admin_resp.houseId is None
    assert admin_resp.userRole == "ADMIN"
    assert "PasswordHash" not in admin_resp.model_dump()

