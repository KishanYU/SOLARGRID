"""Household management API routes."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import household_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_admin
from app.models.user import UserAccount
from app.schemas.household import HouseholdCreate, HouseholdUpdate

router = APIRouter(prefix="/households", tags=["Households"])


@router.get("")
def list_households(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    search: str | None = Query(default=None),
    role: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List households (ADMIN sees all; non-admin scoped to own household)."""
    return household_controller.list_households_controller(
        db, current_user, page, limit, search, role
    )


@router.get("/{house_id}")
def get_household(
    house_id: int,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Retrieve a household by HouseID (ADMIN or own household)."""
    return household_controller.get_household_controller(db, house_id, current_user)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_household(
    payload: HouseholdCreate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Register a new household (ADMIN only)."""
    return household_controller.create_household_controller(db, payload)


@router.put("/{house_id}")
def update_household(
    house_id: int,
    payload: HouseholdUpdate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Update household attributes (ADMIN only)."""
    return household_controller.update_household_controller(db, house_id, payload)


@router.delete("/{house_id}")
def delete_household(
    house_id: int,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Delete a household unless restricted by user accounts or P2P contracts (ADMIN only)."""
    return household_controller.delete_household_controller(db, house_id)
