"""Controller layer for Monthly Settlement endpoints."""

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.schemas.settlement import SettlementCreate, SettlementUpdate
from app.services import settlement_service
from app.utils.responses import success_response


def list_settlements_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    month: str | None,
    status: str | None,
    contract_id: int | None,
) -> dict:
    settlements, pagination = settlement_service.list_settlements(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        month=month,
        status=status,
        contract_id=contract_id,
    )
    return success_response(
        data=[s.model_dump(mode="json") for s in settlements],
        pagination=pagination,
    )


def get_settlement_controller(
    db: Session,
    settlement_id: int,
    current_user: UserAccount,
) -> dict:
    settlement = settlement_service.get_settlement(db, settlement_id, current_user)
    return success_response(data=settlement.model_dump(mode="json"))


def create_settlement_controller(db: Session, payload: SettlementCreate) -> dict:
    created = settlement_service.create_settlement(db, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="Monthly settlement recorded successfully",
    )


def update_settlement_controller(
    db: Session,
    settlement_id: int,
    payload: SettlementUpdate,
) -> dict:
    updated = settlement_service.update_settlement(db, settlement_id, payload)
    return success_response(
        data=updated.model_dump(mode="json"),
        message="Monthly settlement updated successfully",
    )
