"""Authentication and user account management service layer."""

import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.household import Household
from app.models.user import UserAccount
from app.schemas.user import (
    UserCreate,
    UserHouseholdSummary,
    UserMeterSummary,
    UserResponse,
)
from app.utils.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.utils.responses import build_pagination
from app.utils.security import hash_password, verify_password

logger = logging.getLogger(__name__)

_VALID_USER_ROLES = frozenset({"ADMIN", "PROSUMER", "CONSUMER"})
_VALID_ACCOUNT_STATUSES = frozenset({"ACTIVE", "INACTIVE"})


def serialize_user(user: UserAccount) -> UserResponse:
    """Convert UserAccount ORM entity to public UserResponse without PasswordHash."""
    household_summary = (
        UserHouseholdSummary.model_validate(user.household)
        if user.household is not None
        else None
    )
    meter_summary = (
        UserMeterSummary.model_validate(user.household.meter)
        if user.household is not None and user.household.meter is not None
        else None
    )
    base = UserResponse.model_validate(user)
    return base.model_copy(
        update={
            "household": household_summary,
            "meter": meter_summary,
        }
    )


def _load_user_with_context(db: Session, user_id: int) -> UserAccount | None:
    stmt = (
        select(UserAccount)
        .options(joinedload(UserAccount.household).joinedload(Household.meter))
        .where(UserAccount.UserID == user_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def authenticate_user(db: Session, email: str, password: str) -> UserAccount:
    """Verify credentials and account status against live user_account table."""
    normalized_email = email.strip().lower()
    stmt = (
        select(UserAccount)
        .options(joinedload(UserAccount.household).joinedload(Household.meter))
        .where(func.lower(UserAccount.Email) == normalized_email)
    )
    user = db.execute(stmt).unique().scalar_one_or_none()

    password_valid = verify_password(password, user.PasswordHash if user else None)
    if user is None or not password_valid:
        raise UnauthorizedError("Invalid email or password", code="INVALID_CREDENTIALS")

    if user.AccountStatus != "ACTIVE":
        raise ForbiddenError(
            "This account is inactive. Please contact your microgrid administrator.",
            code="ACCOUNT_INACTIVE",
        )

    if user.UserRole == "ADMIN" and user.HouseID is not None:
        raise ForbiddenError("Account configuration error: ADMIN cannot link to a household.")
    if user.UserRole in ("PROSUMER", "CONSUMER") and (
        user.HouseID is None or user.household is None
    ):
        raise ForbiddenError(
            "Account configuration error: household linkage is missing."
        )

    return user


def list_users(
    db: Session,
    page: int = 1,
    limit: int = 10,
    role: str | None = None,
    status: str | None = None,
) -> tuple[list[UserResponse], dict]:
    """Return paginated user accounts filtered by optional role and account status."""
    conditions = []
    if role:
        normalized_role = role.strip().upper()
        if normalized_role not in _VALID_USER_ROLES:
            raise BadRequestError("Invalid user role filter")
        conditions.append(UserAccount.UserRole == normalized_role)

    if status:
        normalized_status = status.strip().upper()
        if normalized_status not in _VALID_ACCOUNT_STATUSES:
            raise BadRequestError("Invalid account status filter")
        conditions.append(UserAccount.AccountStatus == normalized_status)

    count_stmt = select(func.count(UserAccount.UserID)).where(*conditions)
    total = int(db.execute(count_stmt).scalar_one())

    offset = (page - 1) * limit
    data_stmt = (
        select(UserAccount)
        .options(joinedload(UserAccount.household).joinedload(Household.meter))
        .where(*conditions)
        .order_by(UserAccount.UserID.asc())
        .offset(offset)
        .limit(limit)
    )
    users = db.execute(data_stmt).unique().scalars().all()

    return [serialize_user(u) for u in users], build_pagination(page, limit, total)


def create_user(
    db: Session,
    payload: UserCreate,
    *,
    allow_admin: bool = False,
) -> UserResponse:
    """Create a new UserAccount enforcing role, household, uniqueness, and bcrypt hashing."""
    if payload.userRole == "ADMIN" and not allow_admin:
        raise ForbiddenError(
            "Admin accounts cannot be provisioned via the web API; use CLI bootstrap."
        )

    existing = db.execute(
        select(UserAccount.UserID).where(func.lower(UserAccount.Email) == payload.email)
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("An account with this email address already exists", code="EMAIL_EXISTS")

    if payload.userRole == "ADMIN":
        if payload.houseId is not None:
            raise BadRequestError("ADMIN accounts must have HouseID set to NULL")
    else:
        if payload.houseId is None:
            raise BadRequestError("PROSUMER and CONSUMER accounts must have a valid HouseID")

        household = db.execute(
            select(Household).where(Household.HouseID == payload.houseId)
        ).scalar_one_or_none()
        if household is None:
            raise BadRequestError(
                f"Household #{payload.houseId} does not exist.",
                code="INVALID_HOUSEHOLD",
            )

        expected_household_roles = (
            ("PROSUMER", "BOTH") if payload.userRole == "PROSUMER" else ("CONSUMER", "BOTH")
        )
        if household.Role not in expected_household_roles:
            raise BadRequestError(
                f"Household #{household.HouseID} has role {household.Role} and cannot be linked to a {payload.userRole} user account.",
                code="HOUSEHOLD_ROLE_MISMATCH",
            )

    new_user = UserAccount(
        HouseID=None if payload.userRole == "ADMIN" else payload.houseId,
        Name=payload.name,
        Email=payload.email,
        PasswordHash=hash_password(payload.password),
        UserRole=payload.userRole,
        AccountStatus=payload.accountStatus,
    )

    try:
        db.add(new_user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Unable to create user due to unique or foreign key constraint") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_user_with_context(db, new_user.UserID)
    if loaded is None:
        raise NotFoundError("Created user could not be reloaded")

    logger.info("Provisioned user account userId=%s role=%s", loaded.UserID, loaded.UserRole)
    return serialize_user(loaded)


def update_user_status(
    db: Session,
    target_user_id: int,
    account_status: str,
    acting_user: UserAccount,
) -> UserResponse:
    """Activate or deactivate another user's account without altering their role."""
    if target_user_id == acting_user.UserID:
        raise BadRequestError(
            "You cannot modify the status of your own currently authenticated account."
        )

    target_user = _load_user_with_context(db, target_user_id)
    if target_user is None:
        raise NotFoundError(f"User account #{target_user_id} not found")

    target_user.AccountStatus = account_status
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise

    refreshed = _load_user_with_context(db, target_user_id)
    if refreshed is None:
        raise NotFoundError(f"User account #{target_user_id} not found")

    logger.info(
        "Updated account status targetUserId=%s status=%s byUserId=%s",
        target_user_id,
        account_status,
        acting_user.UserID,
    )
    return serialize_user(refreshed)
