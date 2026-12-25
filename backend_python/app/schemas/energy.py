"""Pydantic schemas for EnergyGeneration and EnergyConsumption entities."""

from datetime import date

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import (
    ORM_BASE_CONFIG,
    ComputedDecimal,
    Decimal10_2,
    HouseholdRoleType,
    MeterStatusType,
    NonNegativeDecimal,
    StrictDate,
)


class EnergyGenerationCreate(BaseModel):
    """Schema for recording solar energy generation."""

    meterId: int | None = Field(default=None, gt=0)
    generationDate: StrictDate
    unitsGenerated: NonNegativeDecimal


class EnergyGenerationUpdate(BaseModel):
    """Schema for updating a solar energy generation record."""

    meterId: int | None = Field(default=None, gt=0)
    generationDate: StrictDate | None = None
    unitsGenerated: NonNegativeDecimal | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_field(self) -> "EnergyGenerationUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one generation field must be provided for update")
        return self


class EnergyGenerationResponse(BaseModel):
    """Response schema matching ENERGY_GENERATION columns and optional meter/house metadata."""

    model_config = ORM_BASE_CONFIG

    GenerationID: int
    MeterID: int | None = None
    GenerationDate: date
    UnitsGenerated: Decimal10_2
    HouseID: int | None = None
    OwnerName: str | None = None
    MeterNumber: str | None = None


class EnergyConsumptionCreate(BaseModel):
    """Schema for recording electricity consumption."""

    meterId: int | None = Field(default=None, gt=0)
    consumptionDate: StrictDate
    unitsConsumed: NonNegativeDecimal


class EnergyConsumptionUpdate(BaseModel):
    """Schema for updating an electricity consumption record."""

    meterId: int | None = Field(default=None, gt=0)
    consumptionDate: StrictDate | None = None
    unitsConsumed: NonNegativeDecimal | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_field(self) -> "EnergyConsumptionUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one consumption field must be provided for update")
        return self


class EnergyConsumptionResponse(BaseModel):
    """Response schema matching ENERGY_CONSUMPTION columns and optional meter/house metadata."""

    model_config = ORM_BASE_CONFIG

    ConsumptionID: int
    MeterID: int | None = None
    ConsumptionDate: date
    UnitsConsumed: Decimal10_2
    HouseID: int | None = None
    OwnerName: str | None = None
    MeterNumber: str | None = None


class ReportingPeriodSchema(BaseModel):
    """Reporting period metadata for energy balance calculations."""

    label: str
    monthKey: str | None = None
    startDate: str | None = None
    endDate: str | None = None


class EnergyBalanceTotalsSchema(BaseModel):
    """Aggregate energy balance totals for a reporting period."""

    generatedUnits: ComputedDecimal
    consumedUnits: ComputedDecimal
    surplusUnits: ComputedDecimal
    deficitUnits: ComputedDecimal
    netBalance: ComputedDecimal


class HouseholdEnergyBalanceItem(BaseModel):
    """Period-matched household energy balance entry."""

    houseId: int
    ownerName: str
    address: str
    householdRole: HouseholdRoleType
    meterNumber: str | None = None
    meterStatus: MeterStatusType | None = None
    generatedUnits: ComputedDecimal
    consumedUnits: ComputedDecimal
    surplusUnits: ComputedDecimal
    deficitUnits: ComputedDecimal
    netBalance: ComputedDecimal


class MonthlyHouseholdBalanceItem(BaseModel):
    """Calendar-month grouped household energy summary entry."""

    periodMonth: str
    monthKey: str
    houseId: int
    ownerName: str
    householdRole: HouseholdRoleType
    generatedUnits: ComputedDecimal
    consumedUnits: ComputedDecimal
    surplusUnits: ComputedDecimal
    deficitUnits: ComputedDecimal


class EnergyBalanceResponse(BaseModel):
    """Complete energy balance response for /api/generation/balance and dashboard."""

    reportingPeriod: ReportingPeriodSchema
    totals: EnergyBalanceTotalsSchema
    households: list[HouseholdEnergyBalanceItem]
    monthlyHistory: list[MonthlyHouseholdBalanceItem]
