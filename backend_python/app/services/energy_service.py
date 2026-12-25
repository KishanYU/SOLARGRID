"""Service layer for Energy Generation, Energy Consumption, and Period-Matched Energy Balance."""

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal
import logging
import re

from sqlalchemy import extract, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.energy import EnergyConsumption, EnergyGeneration
from app.models.household import Household
from app.models.meter import MicrogridMeter
from app.models.user import UserAccount
from app.schemas.energy import (
    EnergyBalanceResponse,
    EnergyBalanceTotalsSchema,
    EnergyConsumptionCreate,
    EnergyConsumptionResponse,
    EnergyGenerationCreate,
    EnergyGenerationResponse,
    HouseholdEnergyBalanceItem,
    MonthlyHouseholdBalanceItem,
    ReportingPeriodSchema,
)
from app.utils.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.utils.responses import build_pagination

logger = logging.getLogger(__name__)

_ZERO = Decimal("0.00")
_MONTH_PARAM_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def _to_decimal(val: Decimal | int | float | None) -> Decimal:
    if val is None:
        return _ZERO
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _validate_date_range(start_date: date | None, end_date: date | None) -> None:
    if start_date is not None and end_date is not None and start_date > end_date:
        raise BadRequestError("startDate must be earlier than or equal to endDate.")


def _resolve_house_scope(current_user: UserAccount, house_id: int | None) -> int | None:
    if current_user.UserRole == "ADMIN":
        return house_id
    if house_id is not None and house_id != current_user.HouseID:
        raise ForbiddenError("You can only access energy data for your own household.")
    return current_user.HouseID


def _serialize_generation(record: EnergyGeneration) -> EnergyGenerationResponse:
    meter = record.meter
    household = meter.household if meter is not None else None
    return EnergyGenerationResponse(
        GenerationID=record.GenerationID,
        MeterID=record.MeterID,
        GenerationDate=record.GenerationDate,
        UnitsGenerated=_to_decimal(record.UnitsGenerated),
        HouseID=household.HouseID if household is not None else (meter.HouseID if meter else None),
        OwnerName=household.OwnerName if household is not None else None,
        MeterNumber=meter.MeterNumber if meter is not None else None,
    )


def _serialize_consumption(record: EnergyConsumption) -> EnergyConsumptionResponse:
    meter = record.meter
    household = meter.household if meter is not None else None
    return EnergyConsumptionResponse(
        ConsumptionID=record.ConsumptionID,
        MeterID=record.MeterID,
        ConsumptionDate=record.ConsumptionDate,
        UnitsConsumed=_to_decimal(record.UnitsConsumed),
        HouseID=household.HouseID if household is not None else (meter.HouseID if meter else None),
        OwnerName=household.OwnerName if household is not None else None,
        MeterNumber=meter.MeterNumber if meter is not None else None,
    )


def _load_generation_record(db: Session, generation_id: int) -> EnergyGeneration | None:
    stmt = (
        select(EnergyGeneration)
        .options(joinedload(EnergyGeneration.meter).joinedload(MicrogridMeter.household))
        .where(EnergyGeneration.GenerationID == generation_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def _load_consumption_record(db: Session, consumption_id: int) -> EnergyConsumption | None:
    stmt = (
        select(EnergyConsumption)
        .options(joinedload(EnergyConsumption.meter).joinedload(MicrogridMeter.household))
        .where(EnergyConsumption.ConsumptionID == consumption_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def _resolve_target_meter_for_write(
    db: Session,
    current_user: UserAccount,
    requested_meter_id: int | None,
    *,
    require_prosumer_household: bool,
) -> MicrogridMeter | None:
    """Resolve and strictly authorize target meter ownership (prevents IDOR)."""
    if current_user.UserRole == "ADMIN":
        if requested_meter_id is None:
            return None
        meter = (
            db.execute(
                select(MicrogridMeter)
                .options(joinedload(MicrogridMeter.household))
                .where(MicrogridMeter.MeterID == requested_meter_id)
            )
            .unique()
            .scalar_one_or_none()
        )
        if meter is None:
            raise NotFoundError(f"Smart meter #{requested_meter_id} not found.")
        if (
            require_prosumer_household
            and meter.household is not None
            and meter.household.Role not in ("PROSUMER", "BOTH")
        ):
            raise BadRequestError(
                f"Household #{meter.HouseID} has role {meter.household.Role} and cannot record solar generation.",
                code="INVALID_PROSUMER_METER",
            )
        return meter

    # Non-admin must always operate on their own household's assigned meter
    own_meter = (
        db.execute(
            select(MicrogridMeter)
            .options(joinedload(MicrogridMeter.household))
            .where(MicrogridMeter.HouseID == current_user.HouseID)
        )
        .unique()
        .scalar_one_or_none()
    )

    if requested_meter_id is not None and (
        own_meter is None or requested_meter_id != own_meter.MeterID
    ):
        raise ForbiddenError(
            "You are not authorized to record energy readings for this smart meter."
        )

    if own_meter is None:
        raise BadRequestError(
            "Your household does not have an assigned smart meter.",
            code="METER_NOT_ASSIGNED",
        )

    if require_prosumer_household and (
        own_meter.household is None or own_meter.household.Role not in ("PROSUMER", "BOTH")
    ):
        raise ForbiddenError(
            "Only PROSUMER or BOTH households may record solar generation readings."
        )

    return own_meter


def list_generation(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    start_date: date | None = None,
    end_date: date | None = None,
    house_id: int | None = None,
) -> tuple[list[EnergyGenerationResponse], dict]:
    """List solar generation readings scoped by role and optional date/household filters."""
    if current_user.UserRole not in ("ADMIN", "PROSUMER"):
        raise ForbiddenError("Only ADMIN and PROSUMER users may view solar generation records.")

    _validate_date_range(start_date, end_date)
    scoped_house_id = _resolve_house_scope(current_user, house_id)

    conditions = []
    if start_date is not None:
        conditions.append(EnergyGeneration.GenerationDate >= start_date)
    if end_date is not None:
        conditions.append(EnergyGeneration.GenerationDate <= end_date)
    if scoped_house_id is not None:
        conditions.append(MicrogridMeter.HouseID == scoped_house_id)

    count_from = EnergyGeneration.__table__.outerjoin(
        MicrogridMeter.__table__,
        EnergyGeneration.MeterID == MicrogridMeter.MeterID,
    )
    total = int(
        db.execute(
            select(func.count(EnergyGeneration.GenerationID))
            .select_from(count_from)
            .where(*conditions)
        ).scalar_one()
    )

    offset = (page - 1) * limit
    data_stmt = (
        select(EnergyGeneration)
        .outerjoin(EnergyGeneration.meter)
        .options(joinedload(EnergyGeneration.meter).joinedload(MicrogridMeter.household))
        .where(*conditions)
        .order_by(EnergyGeneration.GenerationDate.desc(), EnergyGeneration.GenerationID.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = db.execute(data_stmt).unique().scalars().all()
    return [_serialize_generation(r) for r in rows], build_pagination(page, limit, total)


def create_generation(
    db: Session,
    current_user: UserAccount,
    payload: EnergyGenerationCreate,
) -> EnergyGenerationResponse:
    """Create a solar generation record inside a transaction with ownership checks."""
    if current_user.UserRole not in ("ADMIN", "PROSUMER"):
        raise ForbiddenError("Only ADMIN and PROSUMER users may record solar generation.")

    target_meter = _resolve_target_meter_for_write(
        db,
        current_user,
        payload.meterId,
        require_prosumer_household=True,
    )

    record = EnergyGeneration(
        MeterID=target_meter.MeterID if target_meter is not None else None,
        GenerationDate=payload.generationDate,
        UnitsGenerated=payload.unitsGenerated,
    )
    try:
        db.add(record)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Generation record violates database integrity rules.") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_generation_record(db, record.GenerationID)
    if loaded is None:
        raise NotFoundError("Created generation record could not be reloaded.")

    logger.info(
        "Created generation record generationId=%s meterId=%s units=%s",
        loaded.GenerationID,
        loaded.MeterID,
        loaded.UnitsGenerated,
    )
    return _serialize_generation(loaded)


def list_consumption(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    start_date: date | None = None,
    end_date: date | None = None,
    house_id: int | None = None,
) -> tuple[list[EnergyConsumptionResponse], dict]:
    """List electricity consumption readings scoped by role and optional filters."""
    _validate_date_range(start_date, end_date)
    scoped_house_id = _resolve_house_scope(current_user, house_id)

    conditions = []
    if start_date is not None:
        conditions.append(EnergyConsumption.ConsumptionDate >= start_date)
    if end_date is not None:
        conditions.append(EnergyConsumption.ConsumptionDate <= end_date)
    if scoped_house_id is not None:
        conditions.append(MicrogridMeter.HouseID == scoped_house_id)

    count_from = EnergyConsumption.__table__.outerjoin(
        MicrogridMeter.__table__,
        EnergyConsumption.MeterID == MicrogridMeter.MeterID,
    )
    total = int(
        db.execute(
            select(func.count(EnergyConsumption.ConsumptionID))
            .select_from(count_from)
            .where(*conditions)
        ).scalar_one()
    )

    offset = (page - 1) * limit
    data_stmt = (
        select(EnergyConsumption)
        .outerjoin(EnergyConsumption.meter)
        .options(joinedload(EnergyConsumption.meter).joinedload(MicrogridMeter.household))
        .where(*conditions)
        .order_by(EnergyConsumption.ConsumptionDate.desc(), EnergyConsumption.ConsumptionID.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = db.execute(data_stmt).unique().scalars().all()
    return [_serialize_consumption(r) for r in rows], build_pagination(page, limit, total)


def create_consumption(
    db: Session,
    current_user: UserAccount,
    payload: EnergyConsumptionCreate,
) -> EnergyConsumptionResponse:
    """Create a consumption record inside a transaction with ownership checks."""
    target_meter = _resolve_target_meter_for_write(
        db,
        current_user,
        payload.meterId,
        require_prosumer_household=False,
    )

    record = EnergyConsumption(
        MeterID=target_meter.MeterID if target_meter is not None else None,
        ConsumptionDate=payload.consumptionDate,
        UnitsConsumed=payload.unitsConsumed,
    )
    try:
        db.add(record)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Consumption record violates database integrity rules.") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_consumption_record(db, record.ConsumptionID)
    if loaded is None:
        raise NotFoundError("Created consumption record could not be reloaded.")

    logger.info(
        "Created consumption record consumptionId=%s meterId=%s units=%s",
        loaded.ConsumptionID,
        loaded.MeterID,
        loaded.UnitsConsumed,
    )
    return _serialize_consumption(loaded)


def _month_bounds(year: int, month: int) -> tuple[date, date, str, str]:
    last_day = calendar.monthrange(year, month)[1]
    start = date(year, month, 1)
    end = date(year, month, last_day)
    return start, end, f"{year:04d}-{month:02d}", start.strftime("%B %Y")


def resolve_reporting_period(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    month: str | None = None,
    house_id: int | None = None,
) -> tuple[date | None, date | None, ReportingPeriodSchema]:
    """Resolve explicit filter range or latest active calendar month from energy records."""
    _validate_date_range(start_date, end_date)

    if start_date is not None or end_date is not None:
        start_str = start_date.isoformat() if start_date else None
        end_str = end_date.isoformat() if end_date else None
        if start_str and end_str:
            label = start_str if start_str == end_str else f"{start_str} to {end_str}"
        elif start_str:
            label = f"From {start_str}"
        else:
            label = f"Up to {end_str}"
        return start_date, end_date, ReportingPeriodSchema(
            label=label,
            monthKey=None,
            startDate=start_str,
            endDate=end_str,
        )

    if month is not None and month.strip():
        match = _MONTH_PARAM_RE.match(month.strip())
        if not match:
            raise BadRequestError("Invalid month format. Expected YYYY-MM.")
        year, mon = int(match.group(1)), int(match.group(2))
        p_start, p_end, month_key, label = _month_bounds(year, mon)
        return p_start, p_end, ReportingPeriodSchema(
            label=label,
            monthKey=month_key,
            startDate=p_start.isoformat(),
            endDate=p_end.isoformat(),
        )

    # Default: latest active calendar month present in generation or consumption records
    gen_max_stmt = select(func.max(EnergyGeneration.GenerationDate)).select_from(
        EnergyGeneration.__table__.outerjoin(
            MicrogridMeter.__table__, EnergyGeneration.MeterID == MicrogridMeter.MeterID
        )
    )
    cons_max_stmt = select(func.max(EnergyConsumption.ConsumptionDate)).select_from(
        EnergyConsumption.__table__.outerjoin(
            MicrogridMeter.__table__, EnergyConsumption.MeterID == MicrogridMeter.MeterID
        )
    )
    if house_id is not None:
        gen_max_stmt = gen_max_stmt.where(MicrogridMeter.HouseID == house_id)
        cons_max_stmt = cons_max_stmt.where(MicrogridMeter.HouseID == house_id)

    max_gen_date = db.execute(gen_max_stmt).scalar_one()
    max_cons_date = db.execute(cons_max_stmt).scalar_one()
    candidates = [d for d in (max_gen_date, max_cons_date) if d is not None]
    reference_date = max(candidates) if candidates else date.today()

    p_start, p_end, month_key, label = _month_bounds(reference_date.year, reference_date.month)
    return p_start, p_end, ReportingPeriodSchema(
        label=label,
        monthKey=month_key,
        startDate=p_start.isoformat(),
        endDate=p_end.isoformat(),
    )


def compute_energy_balance(
    db: Session,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    month: str | None = None,
    house_id: int | None = None,
    include_generation: bool = True,
) -> EnergyBalanceResponse:
    """Compute period-matched household energy balance and calendar-month breakdown."""
    p_start, p_end, period_schema = resolve_reporting_period(
        db,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=house_id,
    )

    hh_stmt = (
        select(Household)
        .options(joinedload(Household.meter))
        .order_by(Household.HouseID.asc())
    )
    if house_id is not None:
        hh_stmt = hh_stmt.where(Household.HouseID == house_id)
    households = db.execute(hh_stmt).unique().scalars().all()

    gen_by_house: dict[int, Decimal] = defaultdict(lambda: _ZERO)
    cons_by_house: dict[int, Decimal] = defaultdict(lambda: _ZERO)

    if include_generation:
        gen_conds = [MicrogridMeter.HouseID.is_not(None)]
        if p_start is not None:
            gen_conds.append(EnergyGeneration.GenerationDate >= p_start)
        if p_end is not None:
            gen_conds.append(EnergyGeneration.GenerationDate <= p_end)
        if house_id is not None:
            gen_conds.append(MicrogridMeter.HouseID == house_id)

        gen_rows = db.execute(
            select(
                MicrogridMeter.HouseID,
                func.coalesce(func.sum(EnergyGeneration.UnitsGenerated), 0),
            )
            .join(EnergyGeneration, EnergyGeneration.MeterID == MicrogridMeter.MeterID)
            .where(*gen_conds)
            .group_by(MicrogridMeter.HouseID)
        ).all()
        for h_id, units in gen_rows:
            if h_id is not None:
                gen_by_house[int(h_id)] = _to_decimal(units)

    cons_conds = [MicrogridMeter.HouseID.is_not(None)]
    if p_start is not None:
        cons_conds.append(EnergyConsumption.ConsumptionDate >= p_start)
    if p_end is not None:
        cons_conds.append(EnergyConsumption.ConsumptionDate <= p_end)
    if house_id is not None:
        cons_conds.append(MicrogridMeter.HouseID == house_id)

    cons_rows = db.execute(
        select(
            MicrogridMeter.HouseID,
            func.coalesce(func.sum(EnergyConsumption.UnitsConsumed), 0),
        )
        .join(EnergyConsumption, EnergyConsumption.MeterID == MicrogridMeter.MeterID)
        .where(*cons_conds)
        .group_by(MicrogridMeter.HouseID)
    ).all()
    for h_id, units in cons_rows:
        if h_id is not None:
            cons_by_house[int(h_id)] = _to_decimal(units)

    household_items: list[HouseholdEnergyBalanceItem] = []
    total_gen = _ZERO
    total_cons = _ZERO
    total_surplus = _ZERO
    total_deficit = _ZERO

    for hh in households:
        g_units = gen_by_house[hh.HouseID]
        c_units = cons_by_house[hh.HouseID]
        net = (g_units - c_units).quantize(Decimal("0.01"))
        surplus = net if net > _ZERO else _ZERO
        deficit = (-net) if net < _ZERO else _ZERO

        total_gen += g_units
        total_cons += c_units
        total_surplus += surplus
        total_deficit += deficit

        household_items.append(
            HouseholdEnergyBalanceItem(
                houseId=hh.HouseID,
                ownerName=hh.OwnerName,
                address=hh.Address,
                householdRole=hh.Role,
                meterNumber=hh.meter.MeterNumber if hh.meter else None,
                meterStatus=hh.meter.MeterStatus if hh.meter else None,
                generatedUnits=g_units,
                consumedUnits=c_units,
                surplusUnits=surplus,
                deficitUnits=deficit,
                netBalance=net,
            )
        )

    # Monthly history grouped strictly by Calendar Month + Household
    household_lookup = {hh.HouseID: hh for hh in households}
    monthly_gen: dict[tuple[int, int, int], Decimal] = defaultdict(lambda: _ZERO)
    monthly_cons: dict[tuple[int, int, int], Decimal] = defaultdict(lambda: _ZERO)

    hist_gen_conds = [MicrogridMeter.HouseID.is_not(None)]
    hist_cons_conds = [MicrogridMeter.HouseID.is_not(None)]
    if start_date is not None:
        hist_gen_conds.append(EnergyGeneration.GenerationDate >= start_date)
        hist_cons_conds.append(EnergyConsumption.ConsumptionDate >= start_date)
    if end_date is not None:
        hist_gen_conds.append(EnergyGeneration.GenerationDate <= end_date)
        hist_cons_conds.append(EnergyConsumption.ConsumptionDate <= end_date)
    if house_id is not None:
        hist_gen_conds.append(MicrogridMeter.HouseID == house_id)
        hist_cons_conds.append(MicrogridMeter.HouseID == house_id)

    if include_generation:
        g_year = extract("year", EnergyGeneration.GenerationDate)
        g_month = extract("month", EnergyGeneration.GenerationDate)
        for yr, mo, h_id, units in db.execute(
            select(
                g_year,
                g_month,
                MicrogridMeter.HouseID,
                func.coalesce(func.sum(EnergyGeneration.UnitsGenerated), 0),
            )
            .join(EnergyGeneration, EnergyGeneration.MeterID == MicrogridMeter.MeterID)
            .where(*hist_gen_conds)
            .group_by(g_year, g_month, MicrogridMeter.HouseID)
        ).all():
            if h_id is not None:
                monthly_gen[(int(yr), int(mo), int(h_id))] = _to_decimal(units)

    c_year = extract("year", EnergyConsumption.ConsumptionDate)
    c_month = extract("month", EnergyConsumption.ConsumptionDate)
    for yr, mo, h_id, units in db.execute(
        select(
            c_year,
            c_month,
            MicrogridMeter.HouseID,
            func.coalesce(func.sum(EnergyConsumption.UnitsConsumed), 0),
        )
        .join(EnergyConsumption, EnergyConsumption.MeterID == MicrogridMeter.MeterID)
        .where(*hist_cons_conds)
        .group_by(c_year, c_month, MicrogridMeter.HouseID)
    ).all():
        if h_id is not None:
            monthly_cons[(int(yr), int(mo), int(h_id))] = _to_decimal(units)

    all_keys = sorted(
        set(monthly_gen.keys()) | set(monthly_cons.keys()),
        key=lambda k: (-k[0], -k[1], k[2]),
    )
    monthly_history: list[MonthlyHouseholdBalanceItem] = []
    for yr, mo, h_id in all_keys:
        hh = household_lookup.get(h_id)
        if hh is None:
            continue
        g_units = monthly_gen[(yr, mo, h_id)]
        c_units = monthly_cons[(yr, mo, h_id)]
        net = g_units - c_units
        monthly_history.append(
            MonthlyHouseholdBalanceItem(
                periodMonth=date(yr, mo, 1).strftime("%B %Y"),
                monthKey=f"{yr:04d}-{mo:02d}",
                houseId=h_id,
                ownerName=hh.OwnerName,
                householdRole=hh.Role,
                generatedUnits=g_units,
                consumedUnits=c_units,
                surplusUnits=net if net > _ZERO else _ZERO,
                deficitUnits=(-net) if net < _ZERO else _ZERO,
            )
        )

    totals = EnergyBalanceTotalsSchema(
        generatedUnits=total_gen.quantize(Decimal("0.01")),
        consumedUnits=total_cons.quantize(Decimal("0.01")),
        surplusUnits=total_surplus.quantize(Decimal("0.01")),
        deficitUnits=total_deficit.quantize(Decimal("0.01")),
        netBalance=(total_gen - total_cons).quantize(Decimal("0.01")),
    )

    return EnergyBalanceResponse(
        reportingPeriod=period_schema,
        totals=totals,
        households=household_items,
        monthlyHistory=monthly_history,
    )


def get_energy_balance(
    db: Session,
    current_user: UserAccount,
    start_date: date | None = None,
    end_date: date | None = None,
    month: str | None = None,
    house_id: int | None = None,
) -> EnergyBalanceResponse:
    """Role-scoped energy balance retrieval for /api/generation/balance and dashboards."""
    scoped_house_id = _resolve_house_scope(current_user, house_id)
    include_generation = current_user.UserRole in ("ADMIN", "PROSUMER")
    return compute_energy_balance(
        db,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=scoped_house_id,
        include_generation=include_generation,
    )
