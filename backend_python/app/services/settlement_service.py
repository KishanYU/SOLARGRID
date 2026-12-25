"""Service layer for Monthly Settlements with transactional cumulative unit limits."""

from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
import logging
import threading

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.contract import P2PContract
from app.models.settlement import MonthlySettlement
from app.models.user import UserAccount
from app.schemas.settlement import SettlementCreate, SettlementResponse, SettlementUpdate
from app.utils.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.utils.responses import build_pagination

logger = logging.getLogger(__name__)

_ZERO = Decimal("0.00")
_VALID_SETTLEMENT_STATUSES = frozenset({"PENDING", "PAID", "FAILED"})
_SQLITE_LOCKS_GUARD = threading.Lock()
_SQLITE_CONTRACT_LOCKS: dict[int, threading.Lock] = defaultdict(threading.Lock)


@contextmanager
def _sqlite_write_serialization(db: Session, contract_id: int):
    """Serialize SQLite test concurrency; MySQL uses InnoDB SELECT ... FOR UPDATE row locks."""
    dialect_name = db.get_bind().dialect.name if db.get_bind() is not None else ""
    if dialect_name != "sqlite":
        yield
        return
    with _SQLITE_LOCKS_GUARD:
        lock = _SQLITE_CONTRACT_LOCKS[contract_id]
    with lock:
        yield


def _to_decimal(val: Decimal | int | float | None) -> Decimal:
    if val is None:
        return _ZERO
    return Decimal(str(val)).quantize(Decimal("0.01"))


def serialize_settlement(settlement: MonthlySettlement) -> SettlementResponse:
    """Serialize MonthlySettlement ORM model with parent contract and household context."""
    contract = settlement.contract
    units_transferred = _to_decimal(settlement.UnitsTransferred)
    price_per_unit = _to_decimal(contract.PricePerUnit) if contract is not None else None
    settlement_value = (
        (units_transferred * price_per_unit).quantize(Decimal("0.01"))
        if price_per_unit is not None
        else None
    )

    return SettlementResponse(
        SettlementID=settlement.SettlementID,
        ContractID=settlement.ContractID,
        SettlementMonth=settlement.SettlementMonth,
        UnitsTransferred=units_transferred,
        SettlementStatus=settlement.SettlementStatus,
        SellerHouseID=contract.SellerHouseID if contract else None,
        BuyerHouseID=contract.BuyerHouseID if contract else None,
        SellerOwnerName=(
            contract.seller_household.OwnerName
            if contract and contract.seller_household
            else None
        ),
        BuyerOwnerName=(
            contract.buyer_household.OwnerName
            if contract and contract.buyer_household
            else None
        ),
        ContractStatus=contract.ContractStatus if contract else None,
        UnitsAgreed=_to_decimal(contract.UnitsAgreed) if contract else None,
        PricePerUnit=price_per_unit,
        SettlementValue=settlement_value,
    )


def _load_settlement(db: Session, settlement_id: int) -> MonthlySettlement | None:
    stmt = (
        select(MonthlySettlement)
        .options(
            joinedload(MonthlySettlement.contract).joinedload(P2PContract.seller_household),
            joinedload(MonthlySettlement.contract).joinedload(P2PContract.buyer_household),
        )
        .where(MonthlySettlement.SettlementID == settlement_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def _lock_contract_and_calculate_settled_units(
    db: Session,
    contract_id: int,
    *,
    exclude_settlement_id: int | None = None,
) -> tuple[P2PContract, Decimal]:
    """Acquire FOR UPDATE locks on contract and its settlements inside the active transaction.

    Locking both parent contract and existing settlement rows ensures InnoDB reads
    latest committed settlement rows under REPEATABLE READ and serializes concurrent requests.
    """
    contract = db.execute(
        select(P2PContract)
        .where(P2PContract.ContractID == contract_id)
        .with_for_update()
    ).scalar_one_or_none()

    if contract is None:
        raise NotFoundError(f"P2P contract #{contract_id} not found.")

    sett_query = (
        select(MonthlySettlement.UnitsTransferred, MonthlySettlement.SettlementStatus)
        .where(MonthlySettlement.ContractID == contract_id)
        .with_for_update()
    )
    if exclude_settlement_id is not None:
        sett_query = sett_query.where(MonthlySettlement.SettlementID != exclude_settlement_id)

    settled_sum = _ZERO
    for units, status_val in db.execute(sett_query).all():
        if (status_val or "PENDING") != "FAILED":
            settled_sum = (settled_sum + _to_decimal(units)).quantize(Decimal("0.01"))

    return contract, settled_sum


def _enforce_cumulative_limit(
    contract: P2PContract,
    existing_settled: Decimal,
    candidate_units: Decimal,
    candidate_status: str,
) -> None:
    if candidate_status == "FAILED":
        return

    units_agreed = _to_decimal(contract.UnitsAgreed)
    remaining_units = max(_ZERO, (units_agreed - existing_settled).quantize(Decimal("0.01")))
    projected_total = (existing_settled + candidate_units).quantize(Decimal("0.01"))

    if projected_total > units_agreed:
        raise BadRequestError(
            f"Settlement exceeds Contract #{contract.ContractID} agreed limit of {units_agreed:.2f} kWh",
            code="SETTLEMENT_LIMIT_EXCEEDED",
            details={
                "remainingUnits": float(remaining_units),
                "unitsAgreed": float(units_agreed),
                "alreadySettled": float(existing_settled),
            },
        )


def list_settlements(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    month: str | None = None,
    status: str | None = None,
    contract_id: int | None = None,
) -> tuple[list[SettlementResponse], dict]:
    """List monthly settlements scoped by household visibility and optional filters."""
    conditions = []

    if contract_id is not None:
        if current_user.UserRole != "ADMIN":
            contract_row = db.execute(
                select(P2PContract).where(P2PContract.ContractID == contract_id)
            ).scalar_one_or_none()
            if contract_row is not None and current_user.HouseID not in (
                contract_row.SellerHouseID,
                contract_row.BuyerHouseID,
            ):
                raise ForbiddenError("You cannot inspect settlements for an unrelated contract.")
        conditions.append(MonthlySettlement.ContractID == contract_id)

    if current_user.UserRole != "ADMIN":
        conditions.append(
            or_(
                P2PContract.SellerHouseID == current_user.HouseID,
                P2PContract.BuyerHouseID == current_user.HouseID,
            )
        )

    if month and month.strip():
        q_month = f"%{month.strip().lower()}%"
        conditions.append(func.lower(MonthlySettlement.SettlementMonth).like(q_month))

    if status:
        normalized_status = status.strip().upper()
        if normalized_status not in _VALID_SETTLEMENT_STATUSES:
            raise BadRequestError(
                "Invalid settlement status filter. Expected PENDING, PAID, or FAILED."
            )
        conditions.append(MonthlySettlement.SettlementStatus == normalized_status)

    count_from = MonthlySettlement.__table__.outerjoin(
        P2PContract.__table__,
        MonthlySettlement.ContractID == P2PContract.ContractID,
    )
    total = int(
        db.execute(
            select(func.count(MonthlySettlement.SettlementID))
            .select_from(count_from)
            .where(*conditions)
        ).scalar_one()
    )

    offset = (page - 1) * limit
    rows = (
        db.execute(
            select(MonthlySettlement)
            .outerjoin(MonthlySettlement.contract)
            .options(
                joinedload(MonthlySettlement.contract).joinedload(P2PContract.seller_household),
                joinedload(MonthlySettlement.contract).joinedload(P2PContract.buyer_household),
            )
            .where(*conditions)
            .order_by(MonthlySettlement.SettlementID.desc())
            .offset(offset)
            .limit(limit)
        )
        .unique()
        .scalars()
        .all()
    )
    return [serialize_settlement(r) for r in rows], build_pagination(page, limit, total)


def get_settlement(
    db: Session,
    settlement_id: int,
    current_user: UserAccount,
) -> SettlementResponse:
    """Retrieve a single monthly settlement enforcing household participation visibility."""
    settlement = _load_settlement(db, settlement_id)
    if settlement is None:
        raise NotFoundError(f"Monthly settlement #{settlement_id} not found.")

    if current_user.UserRole != "ADMIN":
        contract = settlement.contract
        if contract is None or current_user.HouseID not in (
            contract.SellerHouseID,
            contract.BuyerHouseID,
        ):
            raise ForbiddenError("You are not authorized to view this settlement.")

    return serialize_settlement(settlement)


def create_settlement(db: Session, payload: SettlementCreate) -> SettlementResponse:
    """Create a monthly settlement inside a locked transaction enforcing cumulative unit caps."""
    with _sqlite_write_serialization(db, payload.contractId):
        try:
            contract, settled_sum = _lock_contract_and_calculate_settled_units(
                db,
                payload.contractId,
            )

            if contract.ContractStatus == "CANCELLED":
                raise BadRequestError(
                    f"Cannot record a settlement for CANCELLED contract #{contract.ContractID}.",
                    code="CONTRACT_CANCELLED",
                )

            _enforce_cumulative_limit(
                contract,
                existing_settled=settled_sum,
                candidate_units=payload.unitsTransferred,
                candidate_status=payload.settlementStatus,
            )

            settlement = MonthlySettlement(
                ContractID=contract.ContractID,
                SettlementMonth=payload.settlementMonth,
                UnitsTransferred=payload.unitsTransferred,
                SettlementStatus=payload.settlementStatus,
            )
            db.add(settlement)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise BadRequestError("Monthly settlement violates database constraints.") from exc
        except Exception:
            db.rollback()
            raise

    loaded = _load_settlement(db, settlement.SettlementID)
    if loaded is None:
        raise NotFoundError("Created monthly settlement could not be reloaded.")

    logger.info(
        "Created monthly settlement settlementId=%s contractId=%s units=%s status=%s",
        loaded.SettlementID,
        loaded.ContractID,
        loaded.UnitsTransferred,
        loaded.SettlementStatus,
    )
    return serialize_settlement(loaded)


def update_settlement(
    db: Session,
    settlement_id: int,
    payload: SettlementUpdate,
) -> SettlementResponse:
    """Update a monthly settlement inside a locked transaction revalidating cumulative limits."""
    pre_contract_id = db.execute(
        select(MonthlySettlement.ContractID).where(MonthlySettlement.SettlementID == settlement_id)
    ).scalar_one_or_none()
    lock_key = int(pre_contract_id) if pre_contract_id is not None else 0

    with _sqlite_write_serialization(db, lock_key):
        try:
            settlement = db.execute(
                select(MonthlySettlement)
                .where(MonthlySettlement.SettlementID == settlement_id)
                .with_for_update()
            ).scalar_one_or_none()
            if settlement is None:
                raise NotFoundError(f"Monthly settlement #{settlement_id} not found.")

            if settlement.ContractID is None:
                raise BadRequestError(
                    "Settlement is not linked to a P2P contract and cannot be validated.",
                    code="MISSING_CONTRACT_LINK",
                )

            contract, other_settled_sum = _lock_contract_and_calculate_settled_units(
                db,
                settlement.ContractID,
                exclude_settlement_id=settlement_id,
            )

            new_month = (
                payload.settlementMonth
                if "settlementMonth" in payload.model_fields_set and payload.settlementMonth is not None
                else settlement.SettlementMonth
            )
            new_units = (
                payload.unitsTransferred
                if "unitsTransferred" in payload.model_fields_set and payload.unitsTransferred is not None
                else _to_decimal(settlement.UnitsTransferred)
            )
            new_status = (
                payload.settlementStatus
                if "settlementStatus" in payload.model_fields_set and payload.settlementStatus is not None
                else (settlement.SettlementStatus or "PENDING")
            )

            if (
                contract.ContractStatus == "CANCELLED"
                and (settlement.SettlementStatus or "PENDING") == "FAILED"
                and new_status != "FAILED"
            ):
                raise BadRequestError(
                    f"Cannot activate a FAILED settlement on CANCELLED contract #{contract.ContractID}.",
                    code="CONTRACT_CANCELLED",
                )

            _enforce_cumulative_limit(
                contract,
                existing_settled=other_settled_sum,
                candidate_units=new_units,
                candidate_status=new_status,
            )

            settlement.SettlementMonth = new_month
            settlement.UnitsTransferred = new_units
            settlement.SettlementStatus = new_status
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise BadRequestError("Monthly settlement update violates database constraints.") from exc
        except Exception:
            db.rollback()
            raise

    refreshed = _load_settlement(db, settlement_id)
    if refreshed is None:
        raise NotFoundError(f"Monthly settlement #{settlement_id} not found.")

    logger.info(
        "Updated monthly settlement settlementId=%s units=%s status=%s",
        settlement_id,
        refreshed.UnitsTransferred,
        refreshed.SettlementStatus,
    )
    return serialize_settlement(refreshed)
