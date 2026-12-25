"""Application configuration loaded from backend_python/.env via Pydantic Settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"

_DEFAULT_DEV_SECRET = "dev-insecure-change-me-before-production-0000000000000000"


class Settings(BaseSettings):
    """Typed application settings."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database configuration
    DB_HOST: str = "localhost"
    DB_PORT: int = Field(default=3306, ge=1, le=65535)
    DB_USER: str = ""
    DB_PASSWORD: str = ""
    DB_NAME: str = "solar_microgrid_db"
    DATABASE_URL_OVERRIDE: str | None = None

    DB_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60)

    # JWT configuration
    JWT_SECRET_KEY: str = _DEFAULT_DEV_SECRET
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=1, le=10080)

    # App & CORS configuration
    FRONTEND_URL: str = "http://localhost:5173"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    HOST: str = "0.0.0.0"
    PORT: int = Field(default=5000, ge=1, le=65535)
    API_VERSION: str = "1.0.0"

    # Security configuration
    COOKIE_NAME: str = "solargrid_token"
    CSRF_COOKIE_NAME: str = "XSRF-TOKEN"
    CSRF_HEADER_NAME: str = "X-XSRF-TOKEN"
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=10, ge=1, le=1000)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=900, ge=1, le=86400)
    BCRYPT_ROUNDS: int = Field(default=12, ge=4, le=14)

    @field_validator("ENVIRONMENT", mode="before")
    @classmethod
    def _normalize_environment(cls, value: str) -> str:
        return str(value or "development").strip().lower()

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def cors_origins(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/")
            for origin in self.FRONTEND_URL.split(",")
            if origin.strip()
        ]
        if not self.is_production:
            for dev_origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
                if "http://localhost:5173" in origins and dev_origin not in origins:
                    origins.append(dev_origin)
        return origins

    @property
    def sqlalchemy_url(self) -> str | URL:
        if self.DATABASE_URL_OVERRIDE:
            return self.DATABASE_URL_OVERRIDE
        return URL.create(
            drivername="mysql+pymysql",
            username=self.DB_USER or None,
            password=self.DB_PASSWORD or None,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
            query={"charset": "utf8mb4"},
        )

    def validate_runtime_security(self) -> None:
        """Fail fast in production if insecure default JWT secret is still set."""
        if self.is_production:
            if not self.JWT_SECRET_KEY or self.JWT_SECRET_KEY == _DEFAULT_DEV_SECRET:
                raise RuntimeError("JWT_SECRET_KEY must be set to a strong secret in production.")
            if len(self.JWT_SECRET_KEY) < 32:
                raise RuntimeError("JWT_SECRET_KEY must be at least 32 characters in production.")
            if self.BCRYPT_ROUNDS < 10:
                raise RuntimeError("BCRYPT_ROUNDS must be at least 10 in production.")
            if "*" in self.cors_origins:
                raise RuntimeError("Wildcard CORS origin '*' is invalid with credentialed requests in production.")


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
