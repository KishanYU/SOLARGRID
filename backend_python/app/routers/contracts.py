"""P2P contract and marketplace API routes."""

from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import contract_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user, require_admin
from app.models.user import UserAccount
from app.schemas.contract import ContractCreate, ContractUpdate

router = APIRouter(prefix="/contracts", tags=["P2P Contracts"])


@router.get("")
def list_contracts(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List P2P contracts scoped by user participation (ADMIN sees all)."""
    return contract_controller.list_contracts_controller(
        db, current_user, page, limit, status_filter, start_date, end_date
    )


@router.get("/eligible-sellers")
def list_eligible_sellers(
    month: str | None = Query(default=None),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List eligible neighborhood solar sellers with ACTIVE smart meters."""
    return contract_controller.get_eligible_sellers_controller(
        db, current_user, month, start_date, end_date
    )


@router.get("/participants")
def list_trading_participants(
    month: str | None = Query(default=None),
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """List eligible sellers and potential buyers for marketplace contract creation."""
    return contract_controller.get_participants_controller(
        db, current_user, month, start_date, end_date
    )


@router.get("/{contract_id}")
def get_contract(
    contract_id: int,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Get a single P2P contract along with its linked monthly settlements."""
    return contract_controller.get_contract_controller(db, contract_id, current_user)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_contract(
    payload: ContractCreate,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Create a P2P contract validating seller eligibility and participant permissions."""
    return contract_controller.create_contract_controller(db, current_user, payload)


@router.put("/{contract_id}")
def update_contract(
    contract_id: int,
    payload: ContractUpdate,
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Update a P2P contract enforcing state transitions and seller eligibility."""
    return contract_controller.update_contract_controller(
        db, contract_id, current_user, payload
    )


@router.delete("/{contract_id}")
def delete_contract(
    contract_id: int,
    db: Session = Depends(get_db),
    _admin: UserAccount = Depends(require_admin),
) -> dict:
    """Delete a P2P contract (ADMIN only; settlements cascade via DB FK)."""
    return contract_controller.delete_contract_controller(db, contract_id)
