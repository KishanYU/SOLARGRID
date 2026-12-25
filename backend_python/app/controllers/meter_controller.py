"""Controller layer for Smart Meter API operations."""

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.schemas.meter import MeterCreate, MeterUpdate
from app.services import meter_service
from app.utils.responses import success_response


def list_meters_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    status: str | None,
    search: str | None,
) -> dict:
    meters, pagination = meter_service.list_meters(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        status=status,
        search=search,
    )
    return success_response(
        data=[m.model_dump(mode="json") for m in meters],
        pagination=pagination,
    )


def get_meter_controller(
    db: Session,
    meter_id: int,
    current_user: UserAccount,
) -> dict:
    meter = meter_service.get_meter(db, meter_id, current_user)
    return success_response(data=meter.model_dump(mode="json"))


def create_meter_controller(db: Session, payload: MeterCreate) -> dict:
    created = meter_service.create_meter(db, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="Smart meter assigned successfully",
    )


def update_meter_controller(
    db: Session,
    meter_id: int,
    payload: MeterUpdate,
) -> dict:
    updated = meter_service.update_meter(db, meter_id, payload)
    return success_response(
        data=updated.model_dump(mode="json"),
        message="Smart meter updated successfully",
    )


def delete_meter_controller(db: Session, meter_id: int) -> dict:
    meter_service.delete_meter(db, meter_id)
    return success_response(message=f"Smart meter #{meter_id} deleted successfully")
