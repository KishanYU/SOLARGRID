"""Controller layer for Dashboard and Analytics endpoints."""

from datetime import date

from sqlalchemy.orm import Session

from app.models.user import UserAccount
from app.services import dashboard_service
from app.utils.responses import success_response


def get_summary_controller(
    db: Session,
    current_user: UserAccount,
    house_id: int | None,
) -> dict:
    summary = dashboard_service.get_dashboard_summary(db, current_user, house_id=house_id)
    return success_response(data=summary.model_dump(mode="json"))


def get_generation_controller(
    db: Session,
    current_user: UserAccount,
    start_date: date | None,
    end_date: date | None,
    house_id: int | None,
) -> dict:
    series = dashboard_service.get_generation_series(
        db, current_user, start_date=start_date, end_date=end_date, house_id=house_id
    )
    return success_response(data=series.model_dump(mode="json"))


def get_consumption_controller(
    db: Session,
    current_user: UserAccount,
    start_date: date | None,
    end_date: date | None,
    house_id: int | None,
) -> dict:
    series = dashboard_service.get_consumption_series(
        db, current_user, start_date=start_date, end_date=end_date, house_id=house_id
    )
    return success_response(data=series.model_dump(mode="json"))


def get_trading_controller(
    db: Session,
    current_user: UserAccount,
    start_date: date | None,
    end_date: date | None,
    house_id: int | None,
) -> dict:
    trading = dashboard_service.get_trading_stats(
        db, current_user, start_date=start_date, end_date=end_date, house_id=house_id
    )
    return success_response(data=trading.model_dump(mode="json"))


def get_recent_activity_controller(
    db: Session,
    current_user: UserAccount,
    limit: int,
) -> dict:
    recent = dashboard_service.get_recent_activity(db, current_user, limit=limit)
    return success_response(data=recent.model_dump(mode="json"))


def get_energy_balance_controller(
    db: Session,
    current_user: UserAccount,
    start_date: date | None,
    end_date: date | None,
    month: str | None,
    house_id: int | None,
) -> dict:
    balance = dashboard_service.get_dashboard_energy_balance(
        db,
        current_user,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=house_id,
    )
    return success_response(data=balance.model_dump(mode="json"))
