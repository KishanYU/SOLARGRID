"""Energy generation and period energy balance API routes."""

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import energy_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_prosumer_or_admin
from app.models.user import UserAccount
from app.schemas.energy import EnergyGenerationCreate

router = APIRouter(prefix="/generation", tags=["Energy Generation"])


@router.get("")
def list_generation(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(require_prosumer_or_admin),
) -> dict:
    """List solar generation readings (ADMIN and PROSUMER only)."""
    return energy_controller.list_generation_controller(
        db, current_user, page, limit, start_date, end_date, house_id
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_generation(
    payload: EnergyGenerationCreate,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(require_prosumer_or_admin),
) -> dict:
    """Create a solar generation record for an authorized smart meter."""
    return energy_controller.create_generation_controller(db, current_user, payload)


@router.get("/balance")
def get_generation_balance(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    month: str | None = Query(default=None),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Calculate period-matched household energy balance (generated - consumed)."""
    return energy_controller.get_energy_balance_controller(
        db, current_user, start_date, end_date, month, house_id
    )
