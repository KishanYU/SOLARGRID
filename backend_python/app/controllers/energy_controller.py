"""Controller layer for Energy Generation, Consumption, and Energy Balance endpoints."""

from datetime import date

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.schemas.energy import EnergyConsumptionCreate, EnergyGenerationCreate
from app.services import energy_service
from app.utils.responses import success_response


def list_generation_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    start_date: date | None,
    end_date: date | None,
    house_id: int | None,
) -> dict:
    records, pagination = energy_service.list_generation(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        start_date=start_date,
        end_date=end_date,
        house_id=house_id,
    )
    return success_response(
        data=[r.model_dump(mode="json") for r in records],
        pagination=pagination,
    )


def create_generation_controller(
    db: Session,
    current_user: UserAccount,
    payload: EnergyGenerationCreate,
) -> dict:
    created = energy_service.create_generation(db, current_user, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="Generation record created successfully",
    )


def list_consumption_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    start_date: date | None,
    end_date: date | None,
    house_id: int | None,
) -> dict:
    records, pagination = energy_service.list_consumption(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        start_date=start_date,
        end_date=end_date,
        house_id=house_id,
    )
    return success_response(
        data=[r.model_dump(mode="json") for r in records],
        pagination=pagination,
    )


def create_consumption_controller(
    db: Session,
    current_user: UserAccount,
    payload: EnergyConsumptionCreate,
) -> dict:
    created = energy_service.create_consumption(db, current_user, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="Consumption record created successfully",
    )


def get_energy_balance_controller(
    db: Session,
    current_user: UserAccount,
    start_date: date | None,
    end_date: date | None,
    month: str | None,
    house_id: int | None,
) -> dict:
    balance = energy_service.get_energy_balance(
        db,
        current_user=current_user,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=house_id,
    )
    return success_response(data=balance.model_dump(mode="json"))
