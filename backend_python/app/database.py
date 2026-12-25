"""SQLAlchemy 2.0 database engine, session management, and health validation."""

import logging
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Declarative base mapped strictly to existing MySQL tables (never auto-created)."""


def build_engine(settings: Settings) -> Engine:
    """Construct SQLAlchemy 2.0 engine with appropriate pooling configuration."""
    url = settings.sqlalchemy_url
    url_str = str(url)

    if url_str.startswith("sqlite"):
        return create_engine(
            url_str,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            echo=False,
        )

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_recycle=settings.DB_POOL_RECYCLE,
        connect_args={"connect_timeout": 3},
        echo=False,
    )


_settings = get_settings()
engine: Engine = build_engine(_settings)
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    bind=engine,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session with safe cleanup."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def validate_database_connection(db: Session | None = None) -> bool:
    """Execute a lightweight SELECT 1 check without exposing connection details."""
    try:
        if db is not None:
            db.execute(text("SELECT 1"))
        else:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError as exc:
        logger.warning("Database connectivity validation failed: %s", type(exc).__name__)
        return False


def dispose_engine() -> None:
    """Dispose all pooled database connections during application shutdown."""
    engine.dispose()
