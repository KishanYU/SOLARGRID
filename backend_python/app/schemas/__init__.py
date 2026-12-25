"""Pydantic request and response schemas for SOLARGRID entities."""

from app.schemas.contract import (
    ContractCreate,
    ContractDetailResponse,
    ContractResponse,
    ContractSettlementItem,
    ContractUpdate,
)
from app.schemas.energy import (
    EnergyConsumptionCreate,
    EnergyConsumptionResponse,
    EnergyConsumptionUpdate,
    EnergyGenerationCreate,
    EnergyGenerationResponse,
    EnergyGenerationUpdate,
)
from app.schemas.household import HouseholdCreate, HouseholdResponse, HouseholdUpdate
from app.schemas.meter import MeterCreate, MeterResponse, MeterUpdate
from app.schemas.settlement import SettlementCreate, SettlementResponse, SettlementUpdate
from app.schemas.user import (
    LoginRequest,
    UserCreate,
    UserHouseholdSummary,
    UserMeterSummary,
    UserResponse,
    UserStatusUpdate,
    UserUpdate,
)

__all__ = [
    "HouseholdCreate",
    "HouseholdUpdate",
    "HouseholdResponse",
    "MeterCreate",
    "MeterUpdate",
    "MeterResponse",
    "EnergyGenerationCreate",
    "EnergyGenerationUpdate",
    "EnergyGenerationResponse",
    "EnergyConsumptionCreate",
    "EnergyConsumptionUpdate",
    "EnergyConsumptionResponse",
    "ContractCreate",
    "ContractUpdate",
    "ContractResponse",
    "ContractDetailResponse",
    "ContractSettlementItem",
    "SettlementCreate",
    "SettlementUpdate",
    "SettlementResponse",
    "UserCreate",
    "UserUpdate",
    "UserStatusUpdate",
    "LoginRequest",
    "UserResponse",
    "UserHouseholdSummary",
    "UserMeterSummary",
]
