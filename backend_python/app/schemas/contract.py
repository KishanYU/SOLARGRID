"""Pydantic schemas for the P2PContract entity."""

from datetime import date
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.schemas.common import (
    ORM_BASE_CONFIG,
    ComputedDecimal,
    ContractStatusType,
    Decimal10_2,
    HouseholdRoleType,
    MeterStatusType,
    PositiveDecimal,
    SettlementStatusType,
    StrictDate,
    normalize_upper_str,
)
from app.schemas.energy import ReportingPeriodSchema

NormalizedContractStatus = Annotated[ContractStatusType, BeforeValidator(normalize_upper_str)]


class ContractCreate(BaseModel):
    """Schema for creating a P2P energy trading contract."""

    sellerHouseId: int = Field(gt=0)
    buyerHouseId: int = Field(gt=0)
    contractDate: StrictDate
    unitsAgreed: PositiveDecimal
    pricePerUnit: PositiveDecimal
    contractStatus: NormalizedContractStatus = "ACTIVE"

    @model_validator(mode="after")
    def _validate_different_houses(self) -> "ContractCreate":
        if self.sellerHouseId == self.buyerHouseId:
            raise ValueError("SellerHouseID and BuyerHouseID must be different households")
        return self


class ContractUpdate(BaseModel):
    """Schema for updating an existing P2P contract."""

    sellerHouseId: int | None = Field(default=None, gt=0)
    buyerHouseId: int | None = Field(default=None, gt=0)
    contractDate: StrictDate | None = None
    unitsAgreed: PositiveDecimal | None = None
    pricePerUnit: PositiveDecimal | None = None
    contractStatus: NormalizedContractStatus | None = None

    @model_validator(mode="after")
    def _validate_update(self) -> "ContractUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one contract field must be provided for update")
        for field in (
            "sellerHouseId",
            "buyerHouseId",
            "contractDate",
            "unitsAgreed",
            "pricePerUnit",
            "contractStatus",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if (
            self.sellerHouseId is not None
            and self.buyerHouseId is not None
            and self.sellerHouseId == self.buyerHouseId
        ):
            raise ValueError("SellerHouseID and BuyerHouseID must be different households")
        return self


class ContractSettlementItem(BaseModel):
    """Nested settlement item returned in detailed contract views."""

    model_config = ORM_BASE_CONFIG

    SettlementID: int
    ContractID: int | None = None
    SettlementMonth: str
    UnitsTransferred: Decimal10_2
    SettlementStatus: SettlementStatusType | None = "PENDING"


class ContractResponse(BaseModel):
    """Response schema matching P2P_CONTRACT columns and computed ledger fields."""

    model_config = ORM_BASE_CONFIG

    ContractID: int
    SellerHouseID: int | None = None
    BuyerHouseID: int | None = None
    ContractDate: date
    UnitsAgreed: Decimal10_2
    PricePerUnit: Decimal10_2
    ContractStatus: ContractStatusType | None = "ACTIVE"
    SellerOwnerName: str | None = None
    BuyerOwnerName: str | None = None
    SettledUnits: ComputedDecimal | None = None
    RemainingUnits: ComputedDecimal | None = None
    TotalContractValue: ComputedDecimal | None = None


class ContractDetailResponse(ContractResponse):
    """Detailed contract response including linked monthly settlements."""

    settlements: list[ContractSettlementItem] = Field(default_factory=list)


class EligibleSellerItem(BaseModel):
    """Eligible seller household with active smart meter and period surplus."""

    houseId: int
    ownerName: str
    address: str
    householdRole: HouseholdRoleType
    meterNumber: str
    meterStatus: MeterStatusType
    surplusUnits: ComputedDecimal


class PotentialBuyerItem(BaseModel):
    """Neighborhood buyer household with period deficit."""

    houseId: int
    ownerName: str
    address: str
    householdRole: HouseholdRoleType
    deficitUnits: ComputedDecimal


class EligibleSellersResponse(BaseModel):
    """Response payload for GET /api/contracts/eligible-sellers."""

    reportingPeriod: ReportingPeriodSchema
    sellers: list[EligibleSellerItem]


class TradingParticipantsResponse(BaseModel):
    """Response payload for GET /api/contracts/participants."""

    reportingPeriod: ReportingPeriodSchema
    eligibleSellers: list[EligibleSellerItem]
    potentialBuyers: list[PotentialBuyerItem]
