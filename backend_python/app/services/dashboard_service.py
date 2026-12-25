"""Service layer for Dashboard summaries, trend aggregations, trading stats, and activity feed."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.contract import P2PContract
from app.models.energy import EnergyConsumption, EnergyGeneration
from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.settlement import MonthlySettlement
from app.models.user import UserAccount
from app.schemas.dashboard import (
    ActivityFeedItem,
    CalculatedPeriodBalanceSummary,
    ContractStatusBreakdownItem,
    DailyEnergyPoint,
    DailyTradingPoint,
    DashboardEnergySeriesResponse,
    DashboardRecentActivityResponse,
    DashboardSummaryResponse,
    DashboardTradingResponse,
    SettlementStatusBucket,
    SettlementSummarySchema,
)
from app.schemas.energy import EnergyBalanceResponse
from app.services import contract_service, energy_service, settlement_service
from app.utils.exceptions import BadRequestError, ForbiddenError

_ZERO = Decimal("0.00")


def _settlement_sort_date(month_label: str) -> str:
    try:
        return datetime.strptime(month_label.strip(), "%B %Y").strftime("%Y-%m-01")
    except ValueError:
        return ""
def _to_decimal(val: Decimal | int | float | None) -> Decimal:
    if val is None:
        return _ZERO
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _resolve_scope(current_user: UserAccount, house_id: int | None) -> tuple[str, int | None]:
    if current_user.UserRole == "ADMIN":
        return ("HOUSEHOLD" if house_id is not None else "MICROGRID"), house_id
    if current_user.HouseID is None:
        raise ForbiddenError("Account is not linked to a household.")
    if house_id is not None and house_id != current_user.HouseID:
        raise ForbiddenError("You can only view dashboard metrics for your own household.")
    return "HOUSEHOLD", current_user.HouseID


def _validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise BadRequestError("startDate must be earlier than or equal to endDate.")


def _compute_settlement_summary(
    db: Session,
    *,
    scoped_house_id: int | None,
) -> SettlementSummarySchema:
    by_status = {
        "PAID": SettlementStatusBucket(count=0, units=_ZERO),
        "PENDING": SettlementStatusBucket(count=0, units=_ZERO),
        "FAILED": SettlementStatusBucket(count=0, units=_ZERO),
    }

    conditions = []
    stmt = select(
        func.coalesce(MonthlySettlement.SettlementStatus, "PENDING"),
        func.count(MonthlySettlement.SettlementID),
        func.coalesce(func.sum(MonthlySettlement.UnitsTransferred), 0),
    )
    if scoped_house_id is not None:
        stmt = stmt.join(
            P2PContract,
            MonthlySettlement.ContractID == P2PContract.ContractID,
        )
        conditions.append(
            or_(
                P2PContract.SellerHouseID == scoped_house_id,
                P2PContract.BuyerHouseID == scoped_house_id,
            )
        )

    rows = db.execute(
        stmt.where(*conditions).group_by(
            func.coalesce(MonthlySettlement.SettlementStatus, "PENDING")
        )
    ).all()

    total_transferred = _ZERO
    for status_val, cnt, units in rows:
        key = str(status_val or "PENDING").upper()
        unit_dec = _to_decimal(units)
        by_status[key] = SettlementStatusBucket(count=int(cnt), units=unit_dec)
        if key != "FAILED":
            total_transferred = (total_transferred + unit_dec).quantize(Decimal("0.01"))

    return SettlementSummarySchema(
        totalUnitsTransferred=total_transferred,
        byStatus=by_status,
    )


def get_dashboard_summary(
    db: Session,
    current_user: UserAccount,
    house_id: int | None = None,
) -> DashboardSummaryResponse:
    """Compute role-scoped summary KPIs across households, meters, energy, contracts, and settlements."""
    scope, scoped_house_id = _resolve_scope(current_user, house_id)
    include_generation = current_user.UserRole != "CONSUMER"

    # Household counts by role
    household_roles = {"PROSUMER": 0, "CONSUMER": 0, "BOTH": 0}
    hh_conds = [Household.HouseID == scoped_house_id] if scoped_house_id is not None else []
    for role_val, cnt in db.execute(
        select(Household.Role, func.count(Household.HouseID))
        .where(*hh_conds)
        .group_by(Household.Role)
    ).all():
        household_roles[str(role_val).upper()] = int(cnt)
    total_households = sum(household_roles.values())

    # Meter counts by status
    meter_statuses = {"ACTIVE": 0, "INACTIVE": 0, "MAINTENANCE": 0}
    meter_conds = [MicrogridMeter.HouseID == scoped_house_id] if scoped_house_id is not None else []
    for status_val, cnt in db.execute(
        select(
            func.coalesce(MicrogridMeter.MeterStatus, "ACTIVE"),
            func.count(MicrogridMeter.MeterID),
        )
        .where(*meter_conds)
        .group_by(func.coalesce(MicrogridMeter.MeterStatus, "ACTIVE"))
    ).all():
        meter_statuses[str(status_val).upper()] = int(cnt)
    total_meters = sum(meter_statuses.values())
    active_meters = meter_statuses["ACTIVE"]

    # Cumulative generation & consumption totals (separate queries to prevent join multiplication)
    total_generation = _ZERO
    if include_generation:
        gen_stmt = select(func.coalesce(func.sum(EnergyGeneration.UnitsGenerated), 0))
        if scoped_house_id is not None:
            gen_stmt = gen_stmt.join(
                MicrogridMeter,
                EnergyGeneration.MeterID == MicrogridMeter.MeterID,
            ).where(MicrogridMeter.HouseID == scoped_house_id)
        total_generation = _to_decimal(db.execute(gen_stmt).scalar_one())

    cons_stmt = select(func.coalesce(func.sum(EnergyConsumption.UnitsConsumed), 0))
    if scoped_house_id is not None:
        cons_stmt = cons_stmt.join(
            MicrogridMeter,
            EnergyConsumption.MeterID == MicrogridMeter.MeterID,
        ).where(MicrogridMeter.HouseID == scoped_house_id)
    total_consumption = _to_decimal(db.execute(cons_stmt).scalar_one())

    # Contract counts & non-cancelled agreed units
    contract_conds = []
    if scoped_house_id is not None:
        contract_conds.append(
            or_(
                P2PContract.SellerHouseID == scoped_house_id,
                P2PContract.BuyerHouseID == scoped_house_id,
            )
        )
    contract_rows = db.execute(
        select(
            func.coalesce(P2PContract.ContractStatus, "ACTIVE"),
            func.count(P2PContract.ContractID),
            func.coalesce(func.sum(P2PContract.UnitsAgreed), 0),
        )
        .where(*contract_conds)
        .group_by(func.coalesce(P2PContract.ContractStatus, "ACTIVE"))
    ).all()

    active_contracts = 0
    total_units_agreed = _ZERO
    for c_status, cnt, units in contract_rows:
        status_key = str(c_status).upper()
        if status_key == "ACTIVE":
            active_contracts = int(cnt)
        if status_key != "CANCELLED":
            total_units_agreed = (total_units_agreed + _to_decimal(units)).quantize(
                Decimal("0.01")
            )

    settlement_summary = _compute_settlement_summary(db, scoped_house_id=scoped_house_id)

    period_balance = energy_service.compute_energy_balance(
        db,
        house_id=scoped_house_id,
        include_generation=include_generation,
    )

    return DashboardSummaryResponse(
        scope=scope,
        houseId=scoped_house_id,
        totalHouseholds=total_households,
        householdRoles=household_roles,
        totalMeters=total_meters,
        activeMeters=active_meters,
        meterStatuses=meter_statuses,
        totalGeneration=total_generation,
        totalConsumption=total_consumption,
        activeContracts=active_contracts,
        totalUnitsAgreed=total_units_agreed,
        settlementSummary=settlement_summary,
        calculatedPeriodBalance=CalculatedPeriodBalanceSummary(
            reportingPeriod=period_balance.reportingPeriod,
            generatedInPeriod=period_balance.totals.generatedUnits,
            consumedInPeriod=period_balance.totals.consumedUnits,
            surplusInPeriod=period_balance.totals.surplusUnits,
            deficitInPeriod=period_balance.totals.deficitUnits,
        ),
    )


def get_generation_series(
    db: Session,
    current_user: UserAccount,
    start_date: date | None = None,
    end_date: date | None = None,
    house_id: int | None = None,
) -> DashboardEnergySeriesResponse:
    """Return daily solar generation aggregation scoped by role and date range."""
    _validate_date_range(start_date, end_date)
    _scope, scoped_house_id = _resolve_scope(current_user, house_id)

    # Shared AnalyticsPage calls this for CONSUMER too; return zeroed empty series safely
    if current_user.UserRole == "CONSUMER":
        return DashboardEnergySeriesResponse(daily=[], totalUnits=_ZERO)

    conditions = []
    if start_date is not None:
        conditions.append(EnergyGeneration.GenerationDate >= start_date)
    if end_date is not None:
        conditions.append(EnergyGeneration.GenerationDate <= end_date)

    stmt = select(
        EnergyGeneration.GenerationDate,
        func.coalesce(func.sum(EnergyGeneration.UnitsGenerated), 0),
    )
    if scoped_house_id is not None:
        stmt = stmt.join(
            MicrogridMeter,
            EnergyGeneration.MeterID == MicrogridMeter.MeterID,
        )
        conditions.append(MicrogridMeter.HouseID == scoped_house_id)

    rows = db.execute(
        stmt.where(*conditions)
        .group_by(EnergyGeneration.GenerationDate)
        .order_by(EnergyGeneration.GenerationDate.asc())
    ).all()

    daily: list[DailyEnergyPoint] = []
    total_units = _ZERO
    for day_val, units in rows:
        dec_units = _to_decimal(units)
        total_units = (total_units + dec_units).quantize(Decimal("0.01"))
        daily.append(DailyEnergyPoint(date=day_val, totalUnits=dec_units))

    return DashboardEnergySeriesResponse(daily=daily, totalUnits=total_units)


def get_consumption_series(
    db: Session,
    current_user: UserAccount,
    start_date: date | None = None,
    end_date: date | None = None,
    house_id: int | None = None,
) -> DashboardEnergySeriesResponse:
    """Return daily electricity consumption aggregation scoped by role and date range."""
    _validate_date_range(start_date, end_date)
    _scope, scoped_house_id = _resolve_scope(current_user, house_id)

    conditions = []
    if start_date is not None:
        conditions.append(EnergyConsumption.ConsumptionDate >= start_date)
    if end_date is not None:
        conditions.append(EnergyConsumption.ConsumptionDate <= end_date)

    stmt = select(
        EnergyConsumption.ConsumptionDate,
        func.coalesce(func.sum(EnergyConsumption.UnitsConsumed), 0),
    )
    if scoped_house_id is not None:
        stmt = stmt.join(
            MicrogridMeter,
            EnergyConsumption.MeterID == MicrogridMeter.MeterID,
        )
        conditions.append(MicrogridMeter.HouseID == scoped_house_id)

    rows = db.execute(
        stmt.where(*conditions)
        .group_by(EnergyConsumption.ConsumptionDate)
        .order_by(EnergyConsumption.ConsumptionDate.asc())
    ).all()

    daily: list[DailyEnergyPoint] = []
    total_units = _ZERO
    for day_val, units in rows:
        dec_units = _to_decimal(units)
        total_units = (total_units + dec_units).quantize(Decimal("0.01"))
        daily.append(DailyEnergyPoint(date=day_val, totalUnits=dec_units))

    return DashboardEnergySeriesResponse(daily=daily, totalUnits=total_units)


def get_trading_stats(
    db: Session,
    current_user: UserAccount,
    start_date: date | None = None,
    end_date: date | None = None,
    house_id: int | None = None,
) -> DashboardTradingResponse:
    """Compute contract status breakdown, daily trading volume, and non-FAILED settlements."""
    _validate_date_range(start_date, end_date)
    _scope, scoped_house_id = _resolve_scope(current_user, house_id)

    conditions = []
    if scoped_house_id is not None:
        conditions.append(
            or_(
                P2PContract.SellerHouseID == scoped_house_id,
                P2PContract.BuyerHouseID == scoped_house_id,
            )
        )
    if start_date is not None:
        conditions.append(P2PContract.ContractDate >= start_date)
    if end_date is not None:
        conditions.append(P2PContract.ContractDate <= end_date)

    status_map: dict[str, ContractStatusBreakdownItem] = {
        s: ContractStatusBreakdownItem(
            status=s, contractCount=0, totalUnitsAgreed=_ZERO, totalValue=_ZERO
        )
        for s in ("ACTIVE", "COMPLETED", "CANCELLED")
    }

    status_rows = db.execute(
        select(
            func.coalesce(P2PContract.ContractStatus, "ACTIVE"),
            func.count(P2PContract.ContractID),
            func.coalesce(func.sum(P2PContract.UnitsAgreed), 0),
            func.coalesce(func.sum(P2PContract.UnitsAgreed * P2PContract.PricePerUnit), 0),
        )
        .where(*conditions)
        .group_by(func.coalesce(P2PContract.ContractStatus, "ACTIVE"))
    ).all()

    for status_val, cnt, units, total_val in status_rows:
        key = str(status_val).upper()
        status_map[key] = ContractStatusBreakdownItem(
            status=key,
            contractCount=int(cnt),
            totalUnitsAgreed=_to_decimal(units),
            totalValue=_to_decimal(total_val),
        )

    daily_rows = db.execute(
        select(
            P2PContract.ContractDate,
            func.count(P2PContract.ContractID),
            func.coalesce(func.sum(P2PContract.UnitsAgreed), 0),
            func.coalesce(func.sum(P2PContract.UnitsAgreed * P2PContract.PricePerUnit), 0),
        )
        .where(
            *conditions,
            func.coalesce(P2PContract.ContractStatus, "ACTIVE") != "CANCELLED",
        )
        .group_by(P2PContract.ContractDate)
        .order_by(P2PContract.ContractDate.asc())
    ).all()

    daily_trading = [
        DailyTradingPoint(
            date=day_val,
            contractCount=int(cnt),
            totalUnitsAgreed=_to_decimal(units),
            totalValue=_to_decimal(total_val),
        )
        for day_val, cnt, units, total_val in daily_rows
    ]

    settlement_summary = _compute_settlement_summary(db, scoped_house_id=scoped_house_id)

    return DashboardTradingResponse(
        contractsByStatus=[status_map["ACTIVE"], status_map["COMPLETED"], status_map["CANCELLED"]],
        dailyTrading=daily_trading,
        settlementSummary=settlement_summary,
    )


def get_recent_activity(
    db: Session,
    current_user: UserAccount,
    limit: int = 6,
) -> DashboardRecentActivityResponse:
    """Assemble role-scoped recent contracts, settlements, generation, consumption, and unified feed."""
    _scope, _house_id = _resolve_scope(current_user, None)

    recent_contracts, _ = contract_service.list_contracts(
        db, current_user=current_user, page=1, limit=limit
    )
    recent_settlements, _ = settlement_service.list_settlements(
        db, current_user=current_user, page=1, limit=limit
    )

    recent_generation = []
    if current_user.UserRole in ("ADMIN", "PROSUMER"):
        recent_generation, _ = energy_service.list_generation(
            db, current_user=current_user, page=1, limit=limit
        )

    recent_consumption, _ = energy_service.list_consumption(
        db, current_user=current_user, page=1, limit=limit
    )

    activities: list[tuple[str, int, ActivityFeedItem]] = []
    for c in recent_contracts:
        seller_label = c.SellerOwnerName or (
            f"House #{c.SellerHouseID}" if c.SellerHouseID is not None else "Unassigned"
        )
        buyer_label = c.BuyerOwnerName or (
            f"House #{c.BuyerHouseID}" if c.BuyerHouseID is not None else "Unassigned"
        )
        date_str = c.ContractDate.isoformat()
        activities.append(
            (
                date_str,
                c.ContractID,
                ActivityFeedItem(
                    type="CONTRACT",
                    id=c.ContractID,
                    date=date_str,
                    title=f"P2P Contract #{c.ContractID}",
                    description=f"{seller_label} → {buyer_label}",
                    units=c.UnitsAgreed,
                    status=c.ContractStatus,
                ),
            )
        )

    for s in recent_settlements:
        date_str = s.SettlementMonth
        activities.append(
            (
                _settlement_sort_date(s.SettlementMonth),
                s.SettlementID,
                ActivityFeedItem(
                    type="SETTLEMENT",
                    id=s.SettlementID,
                    date=date_str,
                    title=f"Settlement #{s.SettlementID} ({s.SettlementMonth})",
                    description=f"Contract #{s.ContractID}" if s.ContractID else "Unlinked contract",
                    units=s.UnitsTransferred,
                    status=s.SettlementStatus,
                ),
            )
        )

    for g in recent_generation:
        date_str = g.GenerationDate.isoformat()
        activities.append(
            (
                date_str,
                g.GenerationID,
                ActivityFeedItem(
                    type="GENERATION",
                    id=g.GenerationID,
                    date=date_str,
                    title=f"Solar Generation ({g.MeterNumber or 'Unassigned'})",
                    description=g.OwnerName or "Unassigned meter",
                    units=g.UnitsGenerated,
                    status=None,
                ),
            )
        )

    for cons in recent_consumption:
        date_str = cons.ConsumptionDate.isoformat()
        activities.append(
            (
                date_str,
                cons.ConsumptionID,
                ActivityFeedItem(
                    type="CONSUMPTION",
                    id=cons.ConsumptionID,
                    date=date_str,
                    title=f"Electricity Consumption ({cons.MeterNumber or 'Unassigned'})",
                    description=cons.OwnerName or "Unassigned meter",
                    units=cons.UnitsConsumed,
                    status=None,
                ),
            )
        )

    # Sort ISO-dated items chronologically descending, followed by month-labeled settlements by ID desc
    activities.sort(
        key=lambda row: (
            row[0] if len(row[0]) == 10 and row[0][4] == "-" else "",
            row[1],
        ),
        reverse=True,
    )

    return DashboardRecentActivityResponse(
        recentContracts=recent_contracts,
        recentSettlements=recent_settlements,
        recentGeneration=recent_generation,
        recentConsumption=recent_consumption,
        activities=[item for _, _, item in activities[: limit * 2]],
    )


def get_dashboard_energy_balance(
    db: Session,
    current_user: UserAccount,
    start_date: date | None = None,
    end_date: date | None = None,
    month: str | None = None,
    house_id: int | None = None,
) -> EnergyBalanceResponse:
    """Delegate directly to shared energy_service.get_energy_balance (single source of truth)."""
    _resolve_scope(current_user, house_id)
    return energy_service.get_energy_balance(
        db,
        current_user=current_user,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=house_id,
    )
