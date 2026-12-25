"""Pydantic schemas for the MonthlySettlement entity."""

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.schemas.common import (
    ORM_BASE_CONFIG,
    ComputedDecimal,
    ContractStatusType,
    Decimal10_2,
    NonNegativeDecimal,
    SettlementStatusType,
    TrimmedStr,
    normalize_upper_str,
)

NormalizedSettlementStatus = Annotated[SettlementStatusType, BeforeValidator(normalize_upper_str)]


class SettlementCreate(BaseModel):
    """Schema for creating a monthly settlement record."""

    contractId: int = Field(gt=0)
    settlementMonth: TrimmedStr = Field(min_length=1, max_length=20)
    unitsTransferred: NonNegativeDecimal
    settlementStatus: NormalizedSettlementStatus = "PENDING"


class SettlementUpdate(BaseModel):
    """Schema for updating an existing monthly settlement record."""

    settlementMonth: TrimmedStr | None = Field(default=None, min_length=1, max_length=20)
    unitsTransferred: NonNegativeDecimal | None = None
    settlementStatus: NormalizedSettlementStatus | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_field(self) -> "SettlementUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one settlement field must be provided for update")
        for field in ("settlementMonth", "unitsTransferred", "settlementStatus"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SettlementResponse(BaseModel):
    """Response schema matching MONTHLY_SETTLEMENT columns and contract context."""

    model_config = ORM_BASE_CONFIG

    SettlementID: int
    ContractID: int | None = None
    SettlementMonth: str
    UnitsTransferred: Decimal10_2
    SettlementStatus: SettlementStatusType | None = "PENDING"
    SellerHouseID: int | None = None
    BuyerHouseID: int | None = None
    SellerOwnerName: str | None = None
    BuyerOwnerName: str | None = None
    ContractStatus: ContractStatusType | None = None
    UnitsAgreed: Decimal10_2 | None = None
    PricePerUnit: Decimal10_2 | None = None
    SettlementValue: ComputedDecimal | None = None
