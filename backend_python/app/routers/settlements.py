"""Monthly settlement API routes."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import settlement_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_admin
from app.models.user import UserAccount
from app.schemas.settlement import SettlementCreate, SettlementUpdate

router = APIRouter(prefix="/settlements", tags=["Monthly Settlements"])


@router.get("")
def list_settlements(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    month: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    contract_id: int | None = Query(default=None, alias="contractId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List monthly settlements scoped by household participation (ADMIN sees all)."""
    return settlement_controller.list_settlements_controller(
        db, current_user, page, limit, month, status_filter, contract_id
    )


@router.get("/{settlement_id}")
def get_settlement(
    settlement_id: int,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Get a single monthly settlement enforcing household visibility."""
    return settlement_controller.get_settlement_controller(
        db, settlement_id, current_user
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_settlement(
    payload: SettlementCreate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Record a monthly settlement transactionally with cumulative unit cap checks (ADMIN only)."""
    return settlement_controller.create_settlement_controller(db, payload)


@router.put("/{settlement_id}")
def update_settlement(
    settlement_id: int,
    payload: SettlementUpdate,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Update a monthly settlement transactionally with cumulative unit cap checks (ADMIN only)."""
    return settlement_controller.update_settlement_controller(db, settlement_id, payload)
