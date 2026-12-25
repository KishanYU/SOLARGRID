"""Controller layer for Household API operations."""

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.schemas.household import HouseholdCreate, HouseholdUpdate
from app.services import household_service
from app.utils.responses import success_response


def list_households_controller(
    db: Session,
    current_user: UserAccount,
    page: int,
    limit: int,
    search: str | None,
    role: str | None,
) -> dict:
    households, pagination = household_service.list_households(
        db,
        current_user=current_user,
        page=page,
        limit=limit,
        search=search,
        role=role,
    )
    return success_response(
        data=[h.model_dump(mode="json") for h in households],
        pagination=pagination,
    )


def get_household_controller(
    db: Session,
    house_id: int,
    current_user: UserAccount,
) -> dict:
    household = household_service.get_household(db, house_id, current_user)
    return success_response(data=household.model_dump(mode="json"))


def create_household_controller(db: Session, payload: HouseholdCreate) -> dict:
    created = household_service.create_household(db, payload)
    return success_response(
        data=created.model_dump(mode="json"),
        message="Household registered successfully",
    )


def update_household_controller(
    db: Session,
    house_id: int,
    payload: HouseholdUpdate,
) -> dict:
    updated = household_service.update_household(db, house_id, payload)
    return success_response(
        data=updated.model_dump(mode="json"),
        message="Household updated successfully",
    )


def delete_household_controller(db: Session, house_id: int) -> dict:
    household_service.delete_household(db, house_id)
    return success_response(message=f"Household #{house_id} deleted successfully")
