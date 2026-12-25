"""Controller layer for P2P Contract and Marketplace endpoints."""

from datetime import date

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.schemas.contract import ContractCreate, ContractUpdate
from app.services import contract_service
from app.utils.responses import success_response


def list_contracts_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    status: str | None,
    start_date: date | None,
    end_date: date | None,
) -> dict:
    contracts, pagination = contract_service.list_contracts(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        status=status,
        start_date=start_date,
        end_date=end_date,
    )
    return success_response(
        data=[c.model_dump(mode="json") for c in contracts],
        pagination=pagination,
    )


def get_eligible_sellers_controller(
    db: Session,
    current_user: UserAccount,
    month: str | None,
    start_date: date | None,
    end_date: date | None,
) -> dict:
    sellers = contract_service.get_eligible_sellers(
        db,
        current_user,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )
    return success_response(data=sellers.model_dump(mode="json"))


def get_participants_controller(
    db: Session,
    current_user: UserAccount,
    month: str | None,
    start_date: date | None,
    end_date: date | None,
) -> dict:
    participants = contract_service.get_trading_participants(
        db,
        current_user,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )
    return success_response(data=participants.model_dump(mode="json"))


def get_contract_controller(
    db: Session,
    contract_id: int,
    current_user: UserAccount,
) -> dict:
    detail = contract_service.get_contract(db, contract_id, current_user)
    return success_response(data=detail.model_dump(mode="json"))


def create_contract_controller(
    db: Session,
    current_user: UserAccount,
    payload: ContractCreate,
) -> dict:
    created = contract_service.create_contract(db, current_user, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="P2P contract created successfully",
    )


def update_contract_controller(
    db: Session,
    contract_id: int,
    current_user: UserAccount,
    payload: ContractUpdate,
) -> dict:
    updated = contract_service.update_contract(db, contract_id, current_user, payload)
    return success_response(
        data=updated.model_dump(mode="json"),
        message="P2P contract updated successfully",
    )


def delete_contract_controller(db: Session, contract_id: int) -> dict:
    contract_service.delete_contract(db, contract_id)
    return success_response(message=f"P2P contract #{contract_id} deleted successfully")
