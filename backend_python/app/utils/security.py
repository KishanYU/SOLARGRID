"""Cryptographic utilities for bcrypt password hashing, JWT tokens, and auth cookies."""

from datetime import datetime, timedelta, timezone
import secrets
from typing import Any

import bcrypt
from fastapi import Response
import jwt

from app.config import Settings, get_settings
from app.utils.exceptions import BadRequestError, UnauthorizedError

# Precomputed valid bcrypt hash used to keep login verification timing consistent when email is absent.
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(b"solargrid-timing-dummy", bcrypt.gensalt(rounds=10)).decode("utf-8")


def hash_password(plain_password: str, rounds: int | None = None) -> str:
    """Hash a plaintext password using bcrypt."""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72:
        raise BadRequestError("Password must not exceed 72 bytes")
    effective_rounds = rounds if rounds is not None else get_settings().BCRYPT_ROUNDS
    salt = bcrypt.gensalt(rounds=effective_rounds)
    return bcrypt.hashpw(encoded, salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str | None) -> bool:
    """Verify plaintext password against stored bcrypt hash ($2a$/$2b$/$2y$)."""
    if not plain_password or not password_hash:
        bcrypt.checkpw(b"invalid", _DUMMY_BCRYPT_HASH.encode("utf-8"))
        return False
    encoded_pw = plain_password.encode("utf-8")
    if len(encoded_pw) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded_pw, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(
    user_id: int,
    user_role: str,
    house_id: int | None,
    settings: Settings,
) -> str:
    """Generate a signed JWT access token."""
    now = datetime.now(tz=timezone.utc)
    expires_at = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": user_role,
        "houseId": house_id,
        "type": "access",
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Authentication token has expired", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid authentication token", code="INVALID_TOKEN") from exc

    if payload.get("type") != "access":
        raise UnauthorizedError("Invalid authentication token type", code="INVALID_TOKEN")
    return payload


def generate_csrf_token() -> str:
    """Generate a cryptographically random CSRF double-submit token."""
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, csrf_token: str, settings: Settings) -> None:
    """Set readable XSRF-TOKEN cookie compatible with Axios withXSRFToken."""
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )


def set_auth_cookies(
    response: Response,
    access_token: str,
    csrf_token: str,
    settings: Settings,
) -> None:
    """Set HttpOnly JWT cookie (`solargrid_token`) and CSRF cookie (`XSRF-TOKEN`)."""
    response.set_cookie(
        key=settings.COOKIE_NAME,
        value=access_token,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    set_csrf_cookie(response, csrf_token, settings)


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    """Clear authentication and CSRF cookies on logout."""
    response.delete_cookie(
        key=settings.COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
    )
    response.delete_cookie(
        key=settings.CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        samesite="lax",
        secure=settings.is_production,
    )
