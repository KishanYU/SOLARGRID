"""FastAPI authentication and role-based authorization dependencies."""

from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.database import get_db
from app.models.household import Household
from app.models.user import UserAccount
from app.utils.exceptions import ForbiddenError, UnauthorizedError
from app.utils.security import decode_access_token


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UserAccount:
    """Authenticate request via HttpOnly JWT cookie and validate active DB user state."""
    token = request.cookies.get(settings.COOKIE_NAME)
    if not token:
        raise UnauthorizedError("Authentication required")

    payload = decode_access_token(token, settings)
    raw_sub = payload.get("sub")
    try:
        user_id = int(raw_sub)
    except (TypeError, ValueError) as exc:
        raise UnauthorizedError("Invalid authentication subject", code="INVALID_TOKEN") from exc

    stmt = (
        select(UserAccount)
        .options(joinedload(UserAccount.household).joinedload(Household.meter))
        .where(UserAccount.UserID == user_id)
    )
    user = db.execute(stmt).unique().scalar_one_or_none()
    if user is None:
        raise UnauthorizedError("Authenticated account no longer exists")

    if user.AccountStatus != "ACTIVE":
        raise UnauthorizedError("Account is inactive", code="ACCOUNT_INACTIVE")

    if user.UserRole == "ADMIN" and user.HouseID is not None:
        raise UnauthorizedError("Invalid admin household association")
    if user.UserRole in ("PROSUMER", "CONSUMER") and (
        user.HouseID is None or user.household is None
    ):
        raise UnauthorizedError("User account is missing a valid household association")

    return user


def get_current_active_user(
    current_user: UserAccount = Depends(get_current_user),
) -> UserAccount:
    """Dependency representing any active authenticated user."""
    return current_user


def require_roles(*allowed_roles: str) -> Callable[..., UserAccount]:
    """Build a dependency enforcing that the authenticated user holds one of allowed_roles."""

    def _role_guard(
        current_user: UserAccount = Depends(get_current_active_user),
    ) -> UserAccount:
        if current_user.UserRole not in allowed_roles:
            raise ForbiddenError(
                f"Role {current_user.UserRole} is not authorized to access this resource."
            )
        return current_user

    return _role_guard


require_admin = require_roles("ADMIN")
require_prosumer = require_roles("PROSUMER")
require_consumer = require_roles("CONSUMER")
require_prosumer_or_admin = require_roles("ADMIN", "PROSUMER")
