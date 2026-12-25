"""Service layer for P2P Contracts, seller eligibility, and marketplace participants."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
import logging

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.contract import P2PContract
from app.models.household import Household
from app.models.settlement import MonthlySettlement
from app.models.user import UserAccount
from app.schemas.contract import (
    ContractCreate,
    ContractDetailResponse,
    ContractResponse,
    ContractSettlementItem,
    ContractUpdate,
    EligibleSellerItem,
    EligibleSellersResponse,
    PotentialBuyerItem,
    TradingParticipantsResponse,
)
from app.services.energy_service import compute_energy_balance
from app.utils.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.utils.responses import build_pagination

logger = logging.getLogger(__name__)

_ZERO = Decimal("0.00")
_VALID_CONTRACT_STATUSES = frozenset({"ACTIVE", "COMPLETED", "CANCELLED"})


def _to_decimal(val: Decimal | int | float | None) -> Decimal:
    if val is None:
        return _ZERO
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _compute_settled_units_by_contract(
    db: Session,
    contract_ids: list[int],
) -> dict[int, Decimal]:
    if not contract_ids:
        return {}
    rows = db.execute(
        select(
            MonthlySettlement.ContractID,
            func.coalesce(func.sum(MonthlySettlement.UnitsTransferred), 0),
        )
        .where(
            MonthlySettlement.ContractID.in_(contract_ids),
            func.coalesce(MonthlySettlement.SettlementStatus, "PENDING") != "FAILED",
        )
        .group_by(MonthlySettlement.ContractID)
    ).all()
    return {int(cid): _to_decimal(total) for cid, total in rows if cid is not None}


def serialize_contract(
    contract: P2PContract,
    settled_units: Decimal,
) -> ContractResponse:
    """Serialize P2PContract ORM entity with Decimal-computed ledger totals."""
    units_agreed = _to_decimal(contract.UnitsAgreed)
    price_per_unit = _to_decimal(contract.PricePerUnit)
    remaining = max(_ZERO, (units_agreed - settled_units).quantize(Decimal("0.01")))
    total_value = (units_agreed * price_per_unit).quantize(Decimal("0.01"))

    return ContractResponse(
        ContractID=contract.ContractID,
        SellerHouseID=contract.SellerHouseID,
        BuyerHouseID=contract.BuyerHouseID,
        ContractDate=contract.ContractDate,
        UnitsAgreed=units_agreed,
        PricePerUnit=price_per_unit,
        ContractStatus=contract.ContractStatus,
        SellerOwnerName=(
            contract.seller_household.OwnerName if contract.seller_household else None
        ),
        BuyerOwnerName=(
            contract.buyer_household.OwnerName if contract.buyer_household else None
        ),
        SettledUnits=settled_units,
        RemainingUnits=remaining,
        TotalContractValue=total_value,
    )


def _load_contract(db: Session, contract_id: int, *, with_settlements: bool = False) -> P2PContract | None:
    options = [
        joinedload(P2PContract.seller_household),
        joinedload(P2PContract.buyer_household),
    ]
    if with_settlements:
        options.append(joinedload(P2PContract.settlements))
    stmt = (
        select(P2PContract)
        .options(*options)
        .where(P2PContract.ContractID == contract_id)
        .execution_options(populate_existing=True)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def _validate_seller_eligibility(db: Session, seller_house_id: int) -> Household:
    """Enforce CHECK_SELLER rules in Python (mirrors DB trigger on both POST and PUT)."""
    seller = (
        db.execute(
            select(Household)
            .options(joinedload(Household.meter))
            .where(Household.HouseID == seller_house_id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if seller is None:
        raise NotFoundError(f"Seller household #{seller_house_id} not found.")

    if seller.Role not in ("PROSUMER", "BOTH"):
        raise BadRequestError(
            f"Seller Household #{seller.HouseID} has role {seller.Role}; seller must be PROSUMER or BOTH.",
            code="INELIGIBLE_SELLER",
        )

    if seller.meter is None or seller.meter.MeterStatus != "ACTIVE":
        raise BadRequestError(
            f"Seller Household #{seller.HouseID} must have an ACTIVE smart meter to sell energy.",
            code="SELLER_METER_INACTIVE",
        )
    return seller


def _validate_buyer_household(db: Session, buyer_house_id: int) -> Household:
    buyer = db.execute(
        select(Household).where(Household.HouseID == buyer_house_id)
    ).scalar_one_or_none()
    if buyer is None:
        raise NotFoundError(f"Buyer household #{buyer_house_id} not found.")
    return buyer


def _assert_contract_visibility(contract: P2PContract, current_user: UserAccount) -> None:
    if current_user.UserRole == "ADMIN":
        return
    if current_user.HouseID not in (contract.SellerHouseID, contract.BuyerHouseID):
        raise ForbiddenError("You are not authorized to access this P2P contract.")


def list_contracts(
    db: Session,
    current_user: UserAccount,
    page: int = 1,
    limit: int = 10,
    status: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[list[ContractResponse], dict]:
    """List P2P contracts scoped by user role, status, and contract date range."""
    if start_date is not None and end_date is not None and start_date > end_date:
        raise BadRequestError("startDate must be earlier than or equal to endDate.")

    conditions = []
    if current_user.UserRole != "ADMIN":
        conditions.append(
            or_(
                P2PContract.SellerHouseID == current_user.HouseID,
                P2PContract.BuyerHouseID == current_user.HouseID,
            )
        )

    if status:
        normalized_status = status.strip().upper()
        if normalized_status not in _VALID_CONTRACT_STATUSES:
            raise BadRequestError(
                "Invalid contract status filter. Expected ACTIVE, COMPLETED, or CANCELLED."
            )
        conditions.append(P2PContract.ContractStatus == normalized_status)

    if start_date is not None:
        conditions.append(P2PContract.ContractDate >= start_date)
    if end_date is not None:
        conditions.append(P2PContract.ContractDate <= end_date)

    total = int(
        db.execute(select(func.count(P2PContract.ContractID)).where(*conditions)).scalar_one()
    )

    offset = (page - 1) * limit
    contracts = (
        db.execute(
            select(P2PContract)
            .options(
                joinedload(P2PContract.seller_household),
                joinedload(P2PContract.buyer_household),
            )
            .where(*conditions)
            .order_by(P2PContract.ContractDate.desc(), P2PContract.ContractID.desc())
            .offset(offset)
            .limit(limit)
        )
        .unique()
        .scalars()
        .all()
    )

    settled_map = _compute_settled_units_by_contract(db, [c.ContractID for c in contracts])
    serialized = [
        serialize_contract(c, settled_map.get(c.ContractID, _ZERO))
        for c in contracts
    ]
    return serialized, build_pagination(page, limit, total)


def get_contract(
    db: Session,
    contract_id: int,
    current_user: UserAccount,
) -> ContractDetailResponse:
    """Return a single contract with its associated settlements, enforcing visibility."""
    contract = _load_contract(db, contract_id, with_settlements=True)
    if contract is None:
        raise NotFoundError(f"P2P contract #{contract_id} not found.")

    _assert_contract_visibility(contract, current_user)

    settled_units = sum(
        (
            _to_decimal(s.UnitsTransferred)
            for s in contract.settlements
            if (s.SettlementStatus or "PENDING") != "FAILED"
        ),
        start=_ZERO,
    ).quantize(Decimal("0.01"))

    base = serialize_contract(contract, settled_units)
    sorted_settlements = sorted(contract.settlements, key=lambda s: s.SettlementID)
    settlement_items = [
        ContractSettlementItem(
            SettlementID=s.SettlementID,
            ContractID=s.ContractID,
            SettlementMonth=s.SettlementMonth,
            UnitsTransferred=_to_decimal(s.UnitsTransferred),
            SettlementStatus=s.SettlementStatus,
        )
        for s in sorted_settlements
    ]
    return ContractDetailResponse(**base.model_dump(), settlements=settlement_items)


def _compute_marketplace_participants(
    db: Session,
    current_user: UserAccount,
    *,
    month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> TradingParticipantsResponse:
    balance = compute_energy_balance(
        db,
        start_date=start_date,
        end_date=end_date,
        month=month,
        house_id=None,
        include_generation=True,
    )

    exclude_house_id = current_user.HouseID if current_user.UserRole != "ADMIN" else None
    eligible_sellers: list[EligibleSellerItem] = []
    potential_buyers: list[PotentialBuyerItem] = []

    for hh in balance.households:
        if exclude_house_id is not None and hh.houseId == exclude_house_id:
            continue

        if (
            hh.householdRole in ("PROSUMER", "BOTH")
            and hh.meterNumber is not None
            and hh.meterStatus == "ACTIVE"
        ):
            eligible_sellers.append(
                EligibleSellerItem(
                    houseId=hh.houseId,
                    ownerName=hh.ownerName,
                    address=hh.address,
                    householdRole=hh.householdRole,
                    meterNumber=hh.meterNumber,
                    meterStatus=hh.meterStatus,
                    surplusUnits=hh.surplusUnits,
                )
            )

        potential_buyers.append(
            PotentialBuyerItem(
                houseId=hh.houseId,
                ownerName=hh.ownerName,
                address=hh.address,
                householdRole=hh.householdRole,
                deficitUnits=hh.deficitUnits,
            )
        )

    return TradingParticipantsResponse(
        reportingPeriod=balance.reportingPeriod,
        eligibleSellers=eligible_sellers,
        potentialBuyers=potential_buyers,
    )


def get_eligible_sellers(
    db: Session,
    current_user: UserAccount,
    *,
    month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> EligibleSellersResponse:
    """Return eligible PROSUMER/BOTH households with ACTIVE meters and period surplus."""
    participants = _compute_marketplace_participants(
        db,
        current_user,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )
    return EligibleSellersResponse(
        reportingPeriod=participants.reportingPeriod,
        sellers=participants.eligibleSellers,
    )


def get_trading_participants(
    db: Session,
    current_user: UserAccount,
    *,
    month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> TradingParticipantsResponse:
    """Return eligible sellers and potential buyers for P2P marketplace modal."""
    return _compute_marketplace_participants(
        db,
        current_user,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )


def create_contract(
    db: Session,
    current_user: UserAccount,
    payload: ContractCreate,
) -> ContractResponse:
    """Create a P2P contract enforcing role permissions, seller eligibility, and DB constraints."""
    if current_user.UserRole == "CONSUMER":
        if payload.buyerHouseId != current_user.HouseID:
            raise ForbiddenError("Consumers can only create purchase contracts for their own household.")
        if payload.contractStatus != "ACTIVE":
            raise ForbiddenError("Consumers can only create ACTIVE contracts.")
    elif current_user.UserRole == "PROSUMER":
        if current_user.HouseID not in (payload.sellerHouseId, payload.buyerHouseId):
            raise ForbiddenError("Prosumers can only create contracts involving their own household.")
        if payload.contractStatus != "ACTIVE":
            raise ForbiddenError("Prosumers can only create ACTIVE contracts.")

    if payload.sellerHouseId == payload.buyerHouseId:
        raise BadRequestError("Seller and buyer must be different households.", code="SAME_HOUSEHOLD")

    _validate_seller_eligibility(db, payload.sellerHouseId)
    _validate_buyer_household(db, payload.buyerHouseId)

    contract = P2PContract(
        SellerHouseID=payload.sellerHouseId,
        BuyerHouseID=payload.buyerHouseId,
        ContractDate=payload.contractDate,
        UnitsAgreed=payload.unitsAgreed,
        PricePerUnit=payload.pricePerUnit,
        ContractStatus=payload.contractStatus,
    )
    try:
        db.add(contract)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("P2P contract violates database constraints.") from exc
    except Exception:
        db.rollback()
        raise

    loaded = _load_contract(db, contract.ContractID)
    if loaded is None:
        raise NotFoundError("Created contract could not be reloaded.")

    logger.info(
        "Created P2P contract contractId=%s seller=%s buyer=%s units=%s",
        loaded.ContractID,
        loaded.SellerHouseID,
        loaded.BuyerHouseID,
        loaded.UnitsAgreed,
    )
    return serialize_contract(loaded, _ZERO)


def update_contract(
    db: Session,
    contract_id: int,
    current_user: UserAccount,
    payload: ContractUpdate,
) -> ContractResponse:
    """Update a P2P contract, validating permissions and re-validating seller eligibility."""
    contract = _load_contract(db, contract_id, with_settlements=True)
    if contract is None:
        raise NotFoundError(f"P2P contract #{contract_id} not found.")

    _assert_contract_visibility(contract, current_user)

    if current_user.UserRole != "ADMIN":
        non_status_fields = payload.model_fields_set - {"contractStatus"}
        if non_status_fields:
            raise ForbiddenError("Only administrators can modify contract terms other than status.")
        if contract.ContractStatus != "ACTIVE":
            raise BadRequestError(
                f"Only ACTIVE contracts can be updated (current status: {contract.ContractStatus}).",
                code="INVALID_STATUS_TRANSITION",
            )
        if payload.contractStatus == "COMPLETED":
            if not (
                current_user.UserRole == "PROSUMER"
                and contract.SellerHouseID == current_user.HouseID
            ):
                raise ForbiddenError("Only the selling prosumer or an admin can mark a contract COMPLETED.")
        elif payload.contractStatus == "ACTIVE":
            raise BadRequestError("Contract is already ACTIVE.", code="INVALID_STATUS_TRANSITION")
        elif payload.contractStatus != "CANCELLED":
            raise BadRequestError("Invalid target status.", code="INVALID_STATUS_TRANSITION")

    effective_seller_id = (
        payload.sellerHouseId
        if "sellerHouseId" in payload.model_fields_set
        else contract.SellerHouseID
    )
    effective_buyer_id = (
        payload.buyerHouseId
        if "buyerHouseId" in payload.model_fields_set
        else contract.BuyerHouseID
    )
    effective_status = (
        payload.contractStatus
        if "contractStatus" in payload.model_fields_set and payload.contractStatus is not None
        else contract.ContractStatus
    )
    effective_units = (
        payload.unitsAgreed
        if "unitsAgreed" in payload.model_fields_set and payload.unitsAgreed is not None
        else _to_decimal(contract.UnitsAgreed)
    )

    if effective_seller_id is None or effective_buyer_id is None:
        raise BadRequestError("SellerHouseID and BuyerHouseID must be present.")
    if effective_seller_id == effective_buyer_id:
        raise BadRequestError("Seller and buyer must be different households.", code="SAME_HOUSEHOLD")

    if "buyerHouseId" in payload.model_fields_set:
        _validate_buyer_household(db, effective_buyer_id)

    # Re-validate seller eligibility on updates since CHECK_SELLER only runs on BEFORE INSERT
    if "sellerHouseId" in payload.model_fields_set or effective_status != "CANCELLED":
        _validate_seller_eligibility(db, effective_seller_id)

    settled_units = sum(
        (
            _to_decimal(s.UnitsTransferred)
            for s in contract.settlements
            if (s.SettlementStatus or "PENDING") != "FAILED"
        ),
        start=_ZERO,
    ).quantize(Decimal("0.01"))

    if effective_units < settled_units:
        raise BadRequestError(
            f"UnitsAgreed ({effective_units:.2f} kWh) cannot be lower than already settled units ({settled_units:.2f} kWh).",
            code="UNITS_BELOW_SETTLED",
            details={"settledUnits": float(settled_units)},
        )

    if "sellerHouseId" in payload.model_fields_set:
        contract.SellerHouseID = effective_seller_id
    if "buyerHouseId" in payload.model_fields_set:
        contract.BuyerHouseID = effective_buyer_id
    if "contractDate" in payload.model_fields_set and payload.contractDate is not None:
        contract.ContractDate = payload.contractDate
    if "unitsAgreed" in payload.model_fields_set and payload.unitsAgreed is not None:
        contract.UnitsAgreed = payload.unitsAgreed
    if "pricePerUnit" in payload.model_fields_set and payload.pricePerUnit is not None:
        contract.PricePerUnit = payload.pricePerUnit
    if "contractStatus" in payload.model_fields_set and payload.contractStatus is not None:
        contract.ContractStatus = payload.contractStatus

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Contract update violates database constraints.") from exc
    except Exception:
        db.rollback()
        raise

    refreshed = _load_contract(db, contract_id)
    if refreshed is None:
        raise NotFoundError(f"P2P contract #{contract_id} not found.")

    logger.info("Updated P2P contract contractId=%s status=%s", contract_id, refreshed.ContractStatus)
    return serialize_contract(refreshed, settled_units)


def delete_contract(db: Session, contract_id: int) -> None:
    """Delete a P2P contract (cascades monthly settlements via FK_SETTLEMENT_CONTRACT)."""
    contract = db.execute(
        select(P2PContract).where(P2PContract.ContractID == contract_id)
    ).scalar_one_or_none()
    if contract is None:
        raise NotFoundError(f"P2P contract #{contract_id} not found.")

    try:
        db.delete(contract)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BadRequestError("Unable to delete contract due to database constraint.") from exc
    except Exception:
        db.rollback()
        raise

    logger.info("Deleted P2P contract contractId=%s", contract_id)
