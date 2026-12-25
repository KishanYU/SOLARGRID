"""Pydantic schemas for the MicrogridMeter entity."""

from datetime import date
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.schemas.common import (
    ORM_BASE_CONFIG,
    HouseholdRoleType,
    MeterStatusType,
    StrictDate,
    TrimmedStr,
    normalize_upper_str,
)

NormalizedMeterStatus = Annotated[MeterStatusType, BeforeValidator(normalize_upper_str)]


class MeterCreate(BaseModel):
    """Schema for assigning or registering a smart meter."""

    houseId: int | None = Field(default=None, gt=0)
    meterNumber: TrimmedStr = Field(min_length=1, max_length=30)
    installationDate: StrictDate
    meterStatus: NormalizedMeterStatus = "ACTIVE"


class MeterUpdate(BaseModel):
    """Schema for updating an existing smart meter."""

    houseId: int | None = Field(default=None, gt=0)
    meterNumber: TrimmedStr | None = Field(default=None, min_length=1, max_length=30)
    installationDate: StrictDate | None = None
    meterStatus: NormalizedMeterStatus | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_field(self) -> "MeterUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one meter field must be provided for update")
        for field in ("meterNumber", "installationDate", "meterStatus"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class MeterResponse(BaseModel):
    """Response schema matching MICROGRID_METER columns and optional household info."""

    model_config = ORM_BASE_CONFIG

    MeterID: int
    HouseID: int | None = None
    MeterNumber: str
    InstallationDate: date
    MeterStatus: MeterStatusType | None = "ACTIVE"
    OwnerName: str | None = None
    HouseholdRole: HouseholdRoleType | None = None
