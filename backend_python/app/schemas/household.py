"""Pydantic schemas for the Household entity."""

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from app.schemas.common import (
    ORM_BASE_CONFIG,
    HouseholdRoleType,
    MeterStatusType,
    TrimmedStr,
    normalize_upper_str,
)

NormalizedHouseholdRole = Annotated[HouseholdRoleType, BeforeValidator(normalize_upper_str)]


class HouseholdCreate(BaseModel):
    """Schema for registering a new household."""

    ownerName: TrimmedStr = Field(min_length=1, max_length=100)
    address: TrimmedStr = Field(min_length=1, max_length=200)
    role: NormalizedHouseholdRole


class HouseholdUpdate(BaseModel):
    """Schema for updating an existing household."""

    ownerName: TrimmedStr | None = Field(default=None, min_length=1, max_length=100)
    address: TrimmedStr | None = Field(default=None, min_length=1, max_length=200)
    role: NormalizedHouseholdRole | None = None

    @model_validator(mode="after")
    def _ensure_at_least_one_field(self) -> "HouseholdUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one household field must be provided for update")
        for field in ("ownerName", "address", "role"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class HouseholdResponse(BaseModel):
    """Response schema matching HOUSEHOLD columns and optional joined meter metadata."""

    model_config = ORM_BASE_CONFIG

    HouseID: int
    OwnerName: str
    Address: str
    Role: HouseholdRoleType
    MeterID: int | None = None
    MeterNumber: str | None = None
    MeterStatus: MeterStatusType | None = None
