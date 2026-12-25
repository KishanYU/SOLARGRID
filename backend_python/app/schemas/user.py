"""Pydantic schemas for the UserAccount entity and authentication payloads."""

from datetime import date, datetime
import re
from typing import Annotated, Any

from pydantic import (
    AliasChoices,
    BaseModel,
    BeforeValidator,
    Field,
    model_validator,
)

from app.schemas.common import (
    ORM_BASE_CONFIG,
    AccountStatusType,
    HouseholdRoleType,
    MeterStatusType,
    TrimmedStr,
    UserRoleType,
    normalize_upper_str,
)

NormalizedUserRole = Annotated[UserRoleType, BeforeValidator(normalize_upper_str)]
NormalizedAccountStatus = Annotated[AccountStatusType, BeforeValidator(normalize_upper_str)]

_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)


def _normalize_and_validate_email(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Email must be a valid string")
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 150:
        raise ValueError("Email must be between 1 and 150 characters")
    local_part = cleaned.split("@", 1)[0]
    if ".." in cleaned or local_part.startswith(".") or local_part.endswith("."):
        raise ValueError("Invalid email address format")
    if not _EMAIL_REGEX.match(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


NormalizedEmail = Annotated[str, BeforeValidator(_normalize_and_validate_email)]


def _validate_role_house_invariant(role: UserRoleType, house_id: int | None) -> None:
    if role == "ADMIN" and house_id is not None:
        raise ValueError("ADMIN accounts must have HouseID set to NULL")
    if role in ("PROSUMER", "CONSUMER") and house_id is None:
        raise ValueError("PROSUMER and CONSUMER accounts must have a valid HouseID")


class UserCreate(BaseModel):
    """Schema for provisioning a user account (enforces DB trigger invariants)."""

    name: TrimmedStr = Field(min_length=1, max_length=100)
    email: NormalizedEmail = Field(max_length=150)
    password: str = Field(min_length=8, max_length=128)
    userRole: NormalizedUserRole
    houseId: int | None = Field(default=None, gt=0)
    accountStatus: NormalizedAccountStatus = "ACTIVE"

    @model_validator(mode="after")
    def _check_role_house_rule(self) -> "UserCreate":
        _validate_role_house_invariant(self.userRole, self.houseId)
        return self


class UserUpdate(BaseModel):
    """Schema for updating user account attributes."""

    name: TrimmedStr | None = Field(default=None, min_length=1, max_length=100)
    email: NormalizedEmail | None = Field(default=None, max_length=150)
    userRole: NormalizedUserRole | None = None
    houseId: int | None = Field(default=None, gt=0)
    accountStatus: NormalizedAccountStatus | None = None

    @model_validator(mode="after")
    def _validate_update(self) -> "UserUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one user field must be provided for update")
        if self.userRole is not None and "houseId" in self.model_fields_set:
            _validate_role_house_invariant(self.userRole, self.houseId)
        elif self.userRole == "ADMIN" and self.houseId is not None:
            raise ValueError("ADMIN accounts must have HouseID set to NULL")
        elif "houseId" in self.model_fields_set and self.houseId is None and self.userRole in ("PROSUMER", "CONSUMER"):
            raise ValueError("PROSUMER and CONSUMER accounts must have a valid HouseID")
        return self


class UserStatusUpdate(BaseModel):
    """Schema for PATCH /api/auth/users/{id}/status."""

    accountStatus: NormalizedAccountStatus


class LoginRequest(BaseModel):
    """Schema for POST /api/auth/login."""

    email: NormalizedEmail
    password: str = Field(min_length=1, max_length=128)


class UserHouseholdSummary(BaseModel):
    """Nested household context attached to authenticated user responses."""

    model_config = ORM_BASE_CONFIG

    houseId: int = Field(validation_alias=AliasChoices("houseId", "HouseID"))
    ownerName: str = Field(validation_alias=AliasChoices("ownerName", "OwnerName"))
    address: str = Field(validation_alias=AliasChoices("address", "Address"))
    role: HouseholdRoleType = Field(validation_alias=AliasChoices("role", "Role"))


class UserMeterSummary(BaseModel):
    """Nested smart meter context attached to authenticated user responses."""

    model_config = ORM_BASE_CONFIG

    meterId: int = Field(validation_alias=AliasChoices("meterId", "MeterID"))
    meterNumber: str = Field(validation_alias=AliasChoices("meterNumber", "MeterNumber"))
    meterStatus: MeterStatusType | None = Field(
        default="ACTIVE",
        validation_alias=AliasChoices("meterStatus", "MeterStatus"),
    )
    installationDate: date | None = Field(
        default=None,
        validation_alias=AliasChoices("installationDate", "InstallationDate"),
    )


class UserResponse(BaseModel):
    """Public user response schema (explicitly excludes PasswordHash)."""

    model_config = ORM_BASE_CONFIG

    userId: int = Field(validation_alias=AliasChoices("userId", "UserID"))
    houseId: int | None = Field(
        default=None,
        validation_alias=AliasChoices("houseId", "HouseID"),
    )
    name: str = Field(validation_alias=AliasChoices("name", "Name"))
    email: str = Field(validation_alias=AliasChoices("email", "Email"))
    userRole: UserRoleType = Field(validation_alias=AliasChoices("userRole", "UserRole"))
    accountStatus: AccountStatusType | None = Field(
        default="ACTIVE",
        validation_alias=AliasChoices("accountStatus", "AccountStatus"),
    )
    createdAt: datetime | None = Field(
        default=None,
        validation_alias=AliasChoices("createdAt", "CreatedAt"),
    )
    household: UserHouseholdSummary | None = None
    meter: UserMeterSummary | None = None
