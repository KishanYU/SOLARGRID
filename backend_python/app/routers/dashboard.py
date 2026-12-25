"""Dashboard and Analytics API routes."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import dashboard_controller
from app.database import get_db
from app.middleware.auth import get_current_active_user
from app.models.user import UserAccount

router = APIRouter(prefix="/dashboard", tags=["Dashboards & Analytics"])


@router.get("/summary")
def get_dashboard_summary(
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return role-scoped dashboard summary metrics."""
    return dashboard_controller.get_summary_controller(db, current_user, house_id)


@router.get("/generation")
def get_dashboard_generation(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return daily solar generation chart aggregation."""
    return dashboard_controller.get_generation_controller(
        db, current_user, start_date, end_date, house_id
    )


@router.get("/consumption")
def get_dashboard_consumption(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return daily electricity consumption chart aggregation."""
    return dashboard_controller.get_consumption_controller(
        db, current_user, start_date, end_date, house_id
    )


@router.get("/trading")
def get_dashboard_trading(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return P2P contract breakdown, daily trading volume, and settlement statistics."""
    return dashboard_controller.get_trading_controller(
        db, current_user, start_date, end_date, house_id
    )


@router.get("/recent-activity")
def get_recent_activity(
    limit: int = Query(default=6, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return recent contracts, settlements, energy readings, and chronological feed."""
    return dashboard_controller.get_recent_activity_controller(db, current_user, limit)


@router.get("/energy-balance")
def get_dashboard_energy_balance(
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    month: str | None = Query(default=None),
    house_id: int | None = Query(default=None, alias="houseId", ge=1),
    db: Session = Depends(get_db),
    current_user: UserAccount = Depends(get_current_active_user),
) -> dict:
    """Return period-matched household energy balance and monthly breakdown."""
    return dashboard_controller.get_energy_balance_controller(
        db, current_user, start_date, end_date, month, house_id
    )
