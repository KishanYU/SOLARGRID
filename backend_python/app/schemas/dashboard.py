"""Pydantic schemas for Dashboard and Analytics responses."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import ComputedDecimal
from app.schemas.contract import ContractResponse
from app.schemas.energy import (
    EnergyConsumptionResponse,
    EnergyGenerationResponse,
    ReportingPeriodSchema,
)
from app.schemas.settlement import SettlementResponse


class SettlementStatusBucket(BaseModel):
    count: int
    units: ComputedDecimal


class SettlementSummarySchema(BaseModel):
    totalUnitsTransferred: ComputedDecimal
    byStatus: dict[str, SettlementStatusBucket]


class CalculatedPeriodBalanceSummary(BaseModel):
    reportingPeriod: ReportingPeriodSchema
    generatedInPeriod: ComputedDecimal
    consumedInPeriod: ComputedDecimal
    surplusInPeriod: ComputedDecimal
    deficitInPeriod: ComputedDecimal


class DashboardSummaryResponse(BaseModel):
    scope: Literal["MICROGRID", "HOUSEHOLD"]
    houseId: int | None = None
    totalHouseholds: int
    householdRoles: dict[str, int]
    totalMeters: int
    activeMeters: int
    meterStatuses: dict[str, int]
    totalGeneration: ComputedDecimal
    totalConsumption: ComputedDecimal
    activeContracts: int
    totalUnitsAgreed: ComputedDecimal
    settlementSummary: SettlementSummarySchema
    calculatedPeriodBalance: CalculatedPeriodBalanceSummary


class DailyEnergyPoint(BaseModel):
    date: date
    totalUnits: ComputedDecimal


class DashboardEnergySeriesResponse(BaseModel):
    daily: list[DailyEnergyPoint]
    totalUnits: ComputedDecimal


class ContractStatusBreakdownItem(BaseModel):
    status: str
    contractCount: int
    totalUnitsAgreed: ComputedDecimal
    totalValue: ComputedDecimal


class DailyTradingPoint(BaseModel):
    date: date
    contractCount: int
    totalUnitsAgreed: ComputedDecimal
    totalValue: ComputedDecimal


class DashboardTradingResponse(BaseModel):
    contractsByStatus: list[ContractStatusBreakdownItem]
    dailyTrading: list[DailyTradingPoint]
    settlementSummary: SettlementSummarySchema


class ActivityFeedItem(BaseModel):
    type: Literal["GENERATION", "CONSUMPTION", "CONTRACT", "SETTLEMENT"]
    id: int
    date: str | None = None
    title: str
    description: str
    units: ComputedDecimal
    status: str | None = None


class DashboardRecentActivityResponse(BaseModel):
    recentContracts: list[ContractResponse] = Field(default_factory=list)
    recentSettlements: list[SettlementResponse] = Field(default_factory=list)
    recentGeneration: list[EnergyGenerationResponse] = Field(default_factory=list)
    recentConsumption: list[EnergyConsumptionResponse] = Field(default_factory=list)
    activities: list[ActivityFeedItem] = Field(default_factory=list)
