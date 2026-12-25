"""Smart meter management API routes."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import meter_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_admin
from app.models.user import UserAccount
from app.schemas.meter import MeterCreate, MeterUpdate

router = APIRouter(prefix="/meters", tags=["Smart Meters"])


@router.get("")
def list_meters(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List smart meters (ADMIN sees all; PROSUMER/CONSUMER scoped to own household meter)."""
    return meter_controller.list_meters_controller(
        db, current_user, page, limit, status_filter, search
    )


@router.get("/{meter_id}")
def get_meter(
    meter_id: int,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Retrieve a smart meter by MeterID (ADMIN or owning household)."""
    return meter_controller.get_meter_controller(db, meter_id, current_user)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_meter(
    payload: MeterCreate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Create and optionally assign a smart meter enforcing 1:1 per household (ADMIN only)."""
    return meter_controller.create_meter_controller(db, payload)


@router.put("/{meter_id}")
def update_meter(
    meter_id: int,
    payload: MeterUpdate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Update a smart meter enforcing unique MeterNumber and 1:1 HouseID (ADMIN only)."""
    return meter_controller.update_meter_controller(db, meter_id, payload)


@router.delete("/{meter_id}")
def delete_meter(
    meter_id: int,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Delete a smart meter; generation/consumption records cascade in MySQL (ADMIN only)."""
    return meter_controller.delete_meter_controller(db, meter_id)
