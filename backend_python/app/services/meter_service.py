"""Service layer for MicrogridMeter CRUD, 1:1 household enforcement, and visibility scoping."""

import logging

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.user import UserAccount
from app.schemas.meter import MeterCreate, MeterResponse, MeterUpdate
from app.utils.exceptions import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.utils.responses import build_pagination

logger = logging.getLogger(__name__)

_VALID_METER_STATUSES = frozenset({"ACTIVE", "INACTIVE", "MAINTENANCE"})


def serialize_meter(meter: MicrogridMeter) -> MeterResponse:
    """Serialize MicrogridMeter ORM model with optional Household owner and role metadata."""
    household = meter.household
    return MeterResponse(
        MeterID=meter.MeterID,
        HouseID=meter.HouseID,
        MeterNumber=meter.MeterNumber,
        InstallationDate=meter.InstallationDate,
        MeterStatus=meter.MeterStatus,
        OwnerName=household.OwnerName if household is not None else None,
        HouseholdRole=household.Role if household is not None else None,
    )


def _load_meter(db: Session, meter_id: int) -> MicrogridMeter | None:
    stmt = (
        select(MicrogridMeter)
        .options(joinedload(MicrogridMeter.household))
        .where(MicrogridMeter.MeterID == meter_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def list_meters(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    status: str | None = None,
    search: str | None = None,
) -> tuple[list[MeterResponse], dict]:
    """List smart meters with pagination, status filtering, search, and non-admin scoping."""
    conditions = []

    if current_user.UserRole != "ADMIN":
        conditions.append(MicrogridMeter.HouseID == current_user.HouseID)

    if status:
        normalized_status = status.strip().upper()
        if normalized_status not in _VALID_METER_STATUSES:
            raise BadRequestError(
                "Invalid meter status filter. Expected ACTIVE, INACTIVE, or MAINTENANCE."
            )
        conditions.append(MicrogridMeter.MeterStatus == normalized_status)

    base_from = MicrogridMeter.__table__.outerjoin(
        Household.__table__,
        MicrogridMeter.HouseID == Household.HouseID,
    )

    if search and search.strip():
        q_lower = f"%{search.strip().lower()}%"
        conditions.append(
            or_(
                func.lower(MicrogridMeter.MeterNumber).like(q_lower),
                func.lower(Household.OwnerName).like(q_lower),
            )
        )

    count_stmt = select(func.count(MicrogridMeter.MeterID)).select_from(base_from).where(*conditions)
    total = int(db.execute(count_stmt).scalar_one())

    offset = (page - 1) * limit
    data_stmt = (
        select(MicrogridMeter)
        .outerjoin(MicrogridMeter.household)
        .options(joinedload(MicrogridMeter.household))
        .where(*conditions)
        .order_by(MicrogridMeter.MeterID.asc())
        .offset(offset)
        .limit(limit)
    )
    meters = db.execute(data_stmt).unique().scalars().all()
    return [serialize_meter(m) for m in meters], build_pagination(page, limit, total)


def get_meter(
    db: Session,
    meter_id: int,
    current_user: UserAccount,
) -> MeterResponse:
    """Return a single smart meter, restricting non-admins to their household's meter."""
    meter = _load_meter(db, meter_id)
    if meter is None:
        raise NotFoundError(f"Smart meter #{meter_id} not found.")

    if current_user.UserRole != "ADMIN" and meter.HouseID != current_user.HouseID:
        raise ForbiddenError("You can only view the smart meter assigned to your own household.")

    return serialize_meter(meter)


def _validate_meter_uniqueness_and_household(
    db: Session,
    meter_number: str | None,
    house_id: int | None,
    *,
    exclude_meter_id: int | None = None,
    check_house: bool = True,
) -> None:
    if meter_number is not None:
        num_query = select(MicrogridMeter.MeterID).where(
            func.lower(MicrogridMeter.MeterNumber) == meter_number.lower()
        )
        if exclude_meter_id is not None:
            num_query = num_query.where(MicrogridMeter.MeterID != exclude_meter_id)
        if db.execute(num_query).scalar_one_or_none() is not None:
            raise ConflictError(
                f"Smart meter number '{meter_number}' is already registered.",
                code="DUPLICATE_METER_NUMBER",
            )

    if check_house and house_id is not None:
        household = db.execute(
            select(Household.HouseID).where(Household.HouseID == house_id)
        ).scalar_one_or_none()
        if household is None:
            raise NotFoundError(f"Household #{house_id} not found.")

        house_query = select(MicrogridMeter.MeterID).where(MicrogridMeter.HouseID == house_id)
        if exclude_meter_id is not None:
            house_query = house_query.where(MicrogridMeter.MeterID != exclude_meter_id)
        if db.execute(house_query).scalar_one_or_none() is not None:
            raise ConflictError(
                f"Household #{house_id} already has an assigned smart meter (one meter per household).",
                code="HOUSEHOLD_METER_EXISTS",
            )


def create_meter(db: Session, payload: MeterCreate) -> MeterResponse:
    """Create and optionally assign a smart meter while preserving nullable HouseID and 1:1 rule."""
    _validate_meter_uniqueness_and_household(
        db,
        meter_number=payload.meterNumber,
        house_id=payload.houseId,
        check_house=True,
    )

    meter = MicrogridMeter(
        HouseID=payload.houseId,
        MeterNumber=payload.meterNumber,
        InstallationDate=payload.installationDate,
        MeterStatus=payload.meterStatus,
    )
    try:
        db.add(meter)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "Unable to register smart meter due to duplicate meter number or household assignment.",
            code="METER_CONFLICT",
        ) from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_meter(db, meter.MeterID)
    if loaded is None:
        raise NotFoundError("Created smart meter could not be reloaded.")

    logger.info("Created smart meter meterId=%s houseId=%s", loaded.MeterID, loaded.HouseID)
    return serialize_meter(loaded)


def update_meter(
    db: Session,
    meter_id: int,
    payload: MeterUpdate,
) -> MeterResponse:
    """Update an existing smart meter while enforcing MeterNumber uniqueness and 1:1 HouseID."""
    meter = _load_meter(db, meter_id)
    if meter is None:
        raise NotFoundError(f"Smart meter #{meter_id} not found.")

    check_house = "houseId" in payload.model_fields_set
    target_house_id = payload.houseId if check_house else meter.HouseID
    target_number = (
        payload.meterNumber
        if "meterNumber" in payload.model_fields_set and payload.meterNumber is not None
        else None
    )

    _validate_meter_uniqueness_and_household(
        db,
        meter_number=target_number,
        house_id=target_house_id,
        exclude_meter_id=meter_id,
        check_house=check_house,
    )

    if check_house:
        meter.HouseID = payload.houseId
    if target_number is not None:
        meter.MeterNumber = target_number
    if "installationDate" in payload.model_fields_set and payload.installationDate is not None:
        meter.InstallationDate = payload.installationDate
    if "meterStatus" in payload.model_fields_set and payload.meterStatus is not None:
        meter.MeterStatus = payload.meterStatus

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            "Unable to update smart meter due to duplicate meter number or household assignment.",
            code="METER_CONFLICT",
        ) from exc
    except Exception:
        db.rollback()
        raise

    refreshed = _load_meter(db, meter_id)
    if refreshed is None:
        raise NotFoundError(f"Smart meter #{meter_id} not found.")

    logger.info("Updated smart meter meterId=%s", meter_id)
    return serialize_meter(refreshed)


def delete_meter(db: Session, meter_id: int) -> None:
    """Delete a smart meter (associated generation/consumption records cascade in MySQL)."""
    meter = db.execute(
        select(MicrogridMeter).where(MicrogridMeter.MeterID == meter_id)
    ).scalar_one_or_none()
    if meter is None:
        raise NotFoundError(f"Smart meter #{meter_id} not found.")

    try:
        db.delete(meter)
        db.commit()
    except Exception:
        db.rollback()
        raise

    logger.info("Deleted smart meter meterId=%s", meter_id)
