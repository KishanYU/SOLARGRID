"""Shared isolated SQLite test fixtures (never connects to or modifies production MySQL)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.database import get_db
from app.main import app
from app.middleware.rate_limit import login_rate_limiter
from app.models import (
    EnergyConsumption,
    EnergyGeneration,
    Household,
    MicrogridMeter,
    MonthlySettlement,
    P2PContract,
    UserAccount,
)
from app.utils.security import hash_password

_SEEDED_HASHES = {
    "admin": hash_password("AdminPass123!", rounds=4),
    "prosumer": hash_password("ProsumerPass123!", rounds=4),
    "consumer": hash_password("ConsumerPass123!", rounds=4),
    "inactive": hash_password("InactivePass123!", rounds=4),
}

_TEST_SCHEMA_DDL = [
    """
    CREATE TABLE household (
        HouseID INTEGER PRIMARY KEY AUTOINCREMENT,
        OwnerName VARCHAR(100) NOT NULL,
        Address VARCHAR(200) NOT NULL,
        Role VARCHAR(20) NOT NULL CHECK (Role IN ('PROSUMER', 'CONSUMER', 'BOTH'))
    )
    """,
    """
    CREATE TABLE microgrid_meter (
        MeterID INTEGER PRIMARY KEY AUTOINCREMENT,
        HouseID INTEGER NULL UNIQUE REFERENCES household(HouseID) ON DELETE CASCADE,
        MeterNumber VARCHAR(30) NOT NULL UNIQUE,
        InstallationDate DATE NOT NULL,
        MeterStatus VARCHAR(20) DEFAULT 'ACTIVE' CHECK (MeterStatus IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE'))
    )
    """,
    """
    CREATE TABLE energy_generation (
        GenerationID INTEGER PRIMARY KEY AUTOINCREMENT,
        MeterID INTEGER NULL REFERENCES microgrid_meter(MeterID) ON DELETE CASCADE,
        GenerationDate DATE NOT NULL,
        UnitsGenerated NUMERIC(10, 2) NOT NULL CHECK (UnitsGenerated >= 0)
    )
    """,
    """
    CREATE TABLE energy_consumption (
        ConsumptionID INTEGER PRIMARY KEY AUTOINCREMENT,
        MeterID INTEGER NULL REFERENCES microgrid_meter(MeterID) ON DELETE CASCADE,
        ConsumptionDate DATE NOT NULL,
        UnitsConsumed NUMERIC(10, 2) NOT NULL CHECK (UnitsConsumed >= 0)
    )
    """,
    """
    CREATE TABLE p2p_contract (
        ContractID INTEGER PRIMARY KEY AUTOINCREMENT,
        SellerHouseID INTEGER NULL REFERENCES household(HouseID) ON DELETE RESTRICT,
        BuyerHouseID INTEGER NULL REFERENCES household(HouseID) ON DELETE RESTRICT,
        ContractDate DATE NOT NULL,
        UnitsAgreed NUMERIC(10, 2) NOT NULL CHECK (UnitsAgreed > 0),
        PricePerUnit NUMERIC(10, 2) NOT NULL CHECK (PricePerUnit > 0),
        ContractStatus VARCHAR(20) DEFAULT 'ACTIVE' CHECK (ContractStatus IN ('ACTIVE', 'COMPLETED', 'CANCELLED')),
        CHECK (SellerHouseID <> BuyerHouseID)
    )
    """,
    """
    CREATE TABLE monthly_settlement (
        SettlementID INTEGER PRIMARY KEY AUTOINCREMENT,
        ContractID INTEGER NULL REFERENCES p2p_contract(ContractID) ON DELETE CASCADE,
        SettlementMonth VARCHAR(20) NOT NULL,
        UnitsTransferred NUMERIC(10, 2) NOT NULL CHECK (UnitsTransferred >= 0),
        SettlementStatus VARCHAR(20) DEFAULT 'PENDING' CHECK (SettlementStatus IN ('PENDING', 'PAID', 'FAILED'))
    )
    """,
    """
    CREATE TABLE user_account (
        UserID INTEGER PRIMARY KEY AUTOINCREMENT,
        HouseID INTEGER NULL REFERENCES household(HouseID) ON DELETE RESTRICT,
        Name VARCHAR(100) NOT NULL,
        Email VARCHAR(150) NOT NULL UNIQUE,
        PasswordHash VARCHAR(255) NOT NULL,
        UserRole VARCHAR(20) NOT NULL CHECK (UserRole IN ('ADMIN', 'PROSUMER', 'CONSUMER')),
        AccountStatus VARCHAR(20) DEFAULT 'ACTIVE' CHECK (AccountStatus IN ('ACTIVE', 'INACTIVE')),
        CreatedAt TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
]


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        DB_HOST="localhost",
        DB_PORT=3306,
        DB_USER="test_user",
        DB_PASSWORD="",
        DB_NAME="test_isolated_db",
        DATABASE_URL_OVERRIDE="sqlite:///:memory:",
        JWT_SECRET_KEY="test-only-jwt-secret-key-at-least-32-chars-long",
        JWT_ALGORITHM="HS256",
        ACCESS_TOKEN_EXPIRE_MINUTES=30,
        FRONTEND_URL="http://localhost:5173",
        ENVIRONMENT="test",
        LOGIN_RATE_LIMIT_MAX_ATTEMPTS=5,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS=60,
        BCRYPT_ROUNDS=4,
    )


@pytest.fixture()
def db_session():
    """Create an isolated in-memory SQLite database seeded with test fixtures."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    with engine.begin() as conn:
        for ddl in _TEST_SCHEMA_DDL:
            conn.execute(text(ddl))

    TestSessionLocal = sessionmaker(
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        bind=engine,
    )

    session: Session = TestSessionLocal()

    # Seed isolated sample data
    h1 = Household(HouseID=1, OwnerName="Rahul Sharma", Address="Whitefield, Bangalore", Role="PROSUMER")
    h2 = Household(HouseID=2, OwnerName="Ananya Rao", Address="Marathahalli, Bangalore", Role="CONSUMER")
    h3 = Household(HouseID=3, OwnerName="Kiran Kumar", Address="KR Puram, Bangalore", Role="PROSUMER")
    h4 = Household(HouseID=4, OwnerName="Priya Nair", Address="Mahadevapura, Bangalore", Role="CONSUMER")
    h5 = Household(HouseID=5, OwnerName="Arjun Reddy", Address="Brookefield, Bangalore", Role="BOTH")
    session.add_all([h1, h2, h3, h4, h5])
    session.flush()

    m1 = MicrogridMeter(MeterID=1, HouseID=1, MeterNumber="MTR1001", InstallationDate=date(2026, 1, 10), MeterStatus="ACTIVE")
    m2 = MicrogridMeter(MeterID=2, HouseID=2, MeterNumber="MTR1002", InstallationDate=date(2026, 1, 12), MeterStatus="ACTIVE")
    m3 = MicrogridMeter(MeterID=3, HouseID=3, MeterNumber="MTR1003", InstallationDate=date(2026, 1, 15), MeterStatus="ACTIVE")
    m4 = MicrogridMeter(MeterID=4, HouseID=4, MeterNumber="MTR1004", InstallationDate=date(2026, 1, 18), MeterStatus="ACTIVE")
    m5 = MicrogridMeter(MeterID=5, HouseID=5, MeterNumber="MTR1005", InstallationDate=date(2026, 1, 20), MeterStatus="ACTIVE")
    session.add_all([m1, m2, m3, m4, m5])
    session.flush()

    session.add_all([
        EnergyGeneration(MeterID=1, GenerationDate=date(2026, 2, 1), UnitsGenerated=Decimal("15.50")),
        EnergyGeneration(MeterID=3, GenerationDate=date(2026, 2, 1), UnitsGenerated=Decimal("20.00")),
        EnergyConsumption(MeterID=1, ConsumptionDate=date(2026, 2, 1), UnitsConsumed=Decimal("8.00")),
        EnergyConsumption(MeterID=2, ConsumptionDate=date(2026, 2, 1), UnitsConsumed=Decimal("14.00")),
        P2PContract(SellerHouseID=1, BuyerHouseID=2, ContractDate=date(2026, 2, 1), UnitsAgreed=Decimal("10.00"), PricePerUnit=Decimal("5.00"), ContractStatus="ACTIVE"),
        MonthlySettlement(ContractID=1, SettlementMonth="February 2026", UnitsTransferred=Decimal("8.00"), SettlementStatus="PENDING"),
    ])

    session.add_all([
        UserAccount(
            UserID=1,
            HouseID=None,
            Name="Grid Admin",
            Email="admin@solargrid.local",
            PasswordHash=_SEEDED_HASHES["admin"],
            UserRole="ADMIN",
            AccountStatus="ACTIVE",
        ),
        UserAccount(
            UserID=2,
            HouseID=1,
            Name="Rahul Sharma",
            Email="rahul@solargrid.local",
            PasswordHash=_SEEDED_HASHES["prosumer"],
            UserRole="PROSUMER",
            AccountStatus="ACTIVE",
        ),
        UserAccount(
            UserID=3,
            HouseID=2,
            Name="Ananya Rao",
            Email="ananya@solargrid.local",
            PasswordHash=_SEEDED_HASHES["consumer"],
            UserRole="CONSUMER",
            AccountStatus="ACTIVE",
        ),
        UserAccount(
            UserID=4,
            HouseID=4,
            Name="Priya Nair",
            Email="priya.inactive@solargrid.local",
            PasswordHash=_SEEDED_HASHES["inactive"],
            UserRole="CONSUMER",
            AccountStatus="INACTIVE",
        ),
    ])
    session.commit()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def isolated_app(db_session: Session, test_settings: Settings, monkeypatch):
    """Configure FastAPI app with isolated test DB, test settings, and reset rate limiter."""
    login_rate_limiter.clear_all()
    monkeypatch.setattr("app.middleware.security.get_settings", lambda: test_settings)
    monkeypatch.setattr("app.utils.security.get_settings", lambda: test_settings)
    monkeypatch.setattr("app.main.validate_database_connection", lambda _db=None: True)
    monkeypatch.setattr("app.main.dispose_engine", lambda: None)

    def _override_get_db():
        try:
            yield db_session
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        yield app
    finally:
        app.dependency_overrides.clear()
        login_rate_limiter.clear_all()
