"""Service layer for Household CRUD, search/filtering, and restricted deletion rules."""

import logging

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.contract import P2PContract
from app.models.household import Household
from app.models.user import UserAccount
from app.schemas.household import HouseholdCreate, HouseholdResponse, HouseholdUpdate
from app.utils.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.utils.responses import build_pagination

logger = logging.getLogger(__name__)

_VALID_HOUSEHOLD_ROLES = frozenset({"PROSUMER", "CONSUMER", "BOTH"})


def serialize_household(household: Household) -> HouseholdResponse:
    """Serialize Household ORM model along with optional assigned MicrogridMeter fields."""
    meter = household.meter
    return HouseholdResponse(
        HouseID=household.HouseID,
        OwnerName=household.OwnerName,
        Address=household.Address,
        Role=household.Role,
        MeterID=meter.MeterID if meter is not None else None,
        MeterNumber=meter.MeterNumber if meter is not None else None,
        MeterStatus=meter.MeterStatus if meter is not None else None,
    )


def _load_household(db: Session, house_id: int) -> Household | None:
    stmt = (
        select(Household)
        .options(joinedload(Household.meter))
        .where(Household.HouseID == house_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def list_households(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    search: str | None = None,
    role: str | None = None,
) -> tuple[list[HouseholdResponse], dict]:
    """List households with pagination, search, role filtering, and non-admin scoping."""
    conditions = []

    if current_user.UserRole != "ADMIN":
        conditions.append(Household.HouseID == current_user.HouseID)

    if role:
        normalized_role = role.strip().upper()
        if normalized_role not in _VALID_HOUSEHOLD_ROLES:
            raise BadRequestError("Invalid household role filter. Expected PROSUMER, CONSUMER, or BOTH.")
        conditions.append(Household.Role == normalized_role)

    if search and search.strip():
        q = search.strip()
        q_lower = f"%{q.lower()}%"
        search_clauses = [
            func.lower(Household.OwnerName).like(q_lower),
            func.lower(Household.Address).like(q_lower),
            cast(Household.HouseID, String).like(f"%{q}%"),
        ]
        cleaned_id = q.lstrip("#")
        if cleaned_id.isdigit():
            search_clauses.append(Household.HouseID == int(cleaned_id))
        conditions.append(or_(*search_clauses))

    count_stmt = select(func.count(Household.HouseID)).where(*conditions)
    total = int(db.execute(count_stmt).scalar_one())

    offset = (page - 1) * limit
    data_stmt = (
        select(Household)
        .options(joinedload(Household.meter))
        .where(*conditions)
        .order_by(Household.HouseID.asc())
        .offset(offset)
        .limit(limit)
    )
    households = db.execute(data_stmt).unique().scalars().all()
    return [serialize_household(h) for h in households], build_pagination(page, limit, total)


def get_household(
    db: Session,
    house_id: int,
    current_user: UserAccount,
) -> HouseholdResponse:
    """Return a single household with assigned meter details, enforcing role visibility."""
    if current_user.UserRole != "ADMIN" and house_id != current_user.HouseID:
        raise ForbiddenError("You can only view your own household record.")

    household = _load_household(db, house_id)
    if household is None:
        raise NotFoundError(f"Household #{house_id} not found.")
    return serialize_household(household)


def create_household(db: Session, payload: HouseholdCreate) -> HouseholdResponse:
    """Register a new household."""
    household = Household(
        OwnerName=payload.ownerName,
        Address=payload.address,
        Role=payload.role,
    )
    try:
        db.add(household)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Household creation failed constraint validation.") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_household(db, household.HouseID)
    if loaded is None:
        raise NotFoundError("Created household could not be reloaded.")

    logger.info("Created household houseId=%s role=%s", loaded.HouseID, loaded.Role)
    return serialize_household(loaded)


def update_household(
    db: Session,
    house_id: int,
    payload: HouseholdUpdate,
) -> HouseholdResponse:
    """Update an existing household's owner name, address, or energy role."""
    household = _load_household(db, house_id)
    if household is None:
        raise NotFoundError(f"Household #{house_id} not found.")

    if "ownerName" in payload.model_fields_set and payload.ownerName is not None:
        household.OwnerName = payload.ownerName
    if "address" in payload.model_fields_set and payload.address is not None:
        household.Address = payload.address
    if "role" in payload.model_fields_set and payload.role is not None:
        household.Role = payload.role

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Household update failed constraint validation.") from exc
    except Exception:
        db.rollback()
        raise

    refreshed = _load_household(db, house_id)
    if refreshed is None:
        raise NotFoundError(f"Household #{house_id} not found.")

    logger.info("Updated household houseId=%s", house_id)
    return serialize_household(refreshed)


def delete_household(db: Session, house_id: int) -> None:
    """Delete a household unless restricted by linked user accounts or P2P contracts."""
    household = db.execute(
        select(Household).where(Household.HouseID == house_id)
    ).scalar_one_or_none()
    if household is None:
        raise NotFoundError(f"Household #{house_id} not found.")

    user_count = int(
        db.execute(
            select(func.count(UserAccount.UserID)).where(UserAccount.HouseID == house_id)
        ).scalar_one()
    )
    contract_count = int(
        db.execute(
            select(func.count(P2PContract.ContractID)).where(
                or_(
                    P2PContract.SellerHouseID == house_id,
                    P2PContract.BuyerHouseID == house_id,
                )
            )
        ).scalar_one()
    )

    if user_count > 0 or contract_count > 0:
        reasons = []
        if user_count > 0:
            reasons.append(f"{user_count} user account(s)")
        if contract_count > 0:
            reasons.append(f"{contract_count} P2P contract(s)")
        raise ConflictError(
            f"Cannot delete Household #{house_id} because it is referenced by {' and '.join(reasons)}.",
            code="HOUSEHOLD_IN_USE",
            details={"userCount": user_count, "contractCount": contract_count},
        )

    try:
        db.delete(household)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            f"Cannot delete Household #{house_id} because dependent records restrict deletion.",
            code="HOUSEHOLD_IN_USE",
        ) from exc
    except Exception:
        db.rollback()
        raise

    logger.info("Deleted household houseId=%s", house_id)
