"""Shared Pydantic types, literals, and validators matching MySQL schema constraints."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BeforeValidator, ConfigDict, PlainSerializer

HouseholdRoleType = Literal["PROSUMER", "CONSUMER", "BOTH"]
MeterStatusType = Literal["ACTIVE", "INACTIVE", "MAINTENANCE"]
ContractStatusType = Literal["ACTIVE", "COMPLETED", "CANCELLED"]
SettlementStatusType = Literal["PENDING", "PAID", "FAILED"]
UserRoleType = Literal["ADMIN", "PROSUMER", "CONSUMER"]
AccountStatusType = Literal["ACTIVE", "INACTIVE"]

MAX_DECIMAL_10_2 = Decimal("99999999.99")

ORM_BASE_CONFIG = ConfigDict(
    from_attributes=True,
    populate_by_name=True,
    extra="ignore",
)


def strip_required_str(value: Any) -> Any:
    """Strip whitespace and reject empty strings."""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Value must not be empty or whitespace only")
        return stripped
    return value


def normalize_upper_str(value: Any) -> Any:
    """Strip and uppercase string enum-like fields before Literal validation."""
    if isinstance(value, str):
        return value.strip().upper()
    return value


def validate_calendar_date(value: Any) -> date:
    """Accept date objects or strict ISO YYYY-MM-DD strings without silent int/datetime coercion."""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        raise ValueError("Date must be an ISO YYYY-MM-DD string or date object")
    if isinstance(value, datetime):
        raise ValueError("Date must not include a time component; provide YYYY-MM-DD")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        try:
            return date.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError("Date must be a valid YYYY-MM-DD calendar date") from exc
    raise ValueError("Invalid date value")


def _parse_decimal_10_2(value: Any) -> Decimal:
    """Parse value into a finite Decimal fitting DECIMAL(10, 2)."""
    if isinstance(value, bool):
        raise ValueError("Numeric field cannot be a boolean")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise ValueError("Must be a valid decimal number") from exc

    if not dec.is_finite():
        raise ValueError("Numeric value must be finite")

    normalized = dec.normalize()
    exponent = normalized.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError("Value cannot have more than 2 decimal places")

    if abs(dec) > MAX_DECIMAL_10_2:
        raise ValueError("Value exceeds DECIMAL(10, 2) maximum (99999999.99)")

    return dec.quantize(Decimal("0.01"))


def _ensure_non_negative(value: Decimal) -> Decimal:
    if value < Decimal("0.00"):
        raise ValueError("Value must be greater than or equal to 0")
    return value


def _ensure_positive(value: Decimal) -> Decimal:
    if value <= Decimal("0.00"):
        raise ValueError("Value must be greater than 0")
    return value


def _parse_computed_decimal(value: Any) -> Decimal:
    """Parse finite computed decimal rounded to 2 decimal places without column cap."""
    if isinstance(value, bool):
        raise ValueError("Numeric field cannot be a boolean")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise ValueError("Must be a valid decimal number") from exc
    if not dec.is_finite():
        raise ValueError("Numeric value must be finite")
    return dec.quantize(Decimal("0.01"))


def _serialize_decimal_json(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


TrimmedStr = Annotated[str, BeforeValidator(strip_required_str)]
UpperStr = Annotated[str, BeforeValidator(normalize_upper_str)]
StrictDate = Annotated[date, BeforeValidator(validate_calendar_date)]

ComputedDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_computed_decimal),
    PlainSerializer(_serialize_decimal_json, return_type=float, when_used="json"),
]
Decimal10_2 = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal_10_2),
    PlainSerializer(_serialize_decimal_json, return_type=float, when_used="json"),
]
NonNegativeDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal_10_2),
    AfterValidator(_ensure_non_negative),
    PlainSerializer(_serialize_decimal_json, return_type=float, when_used="json"),
]
PositiveDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal_10_2),
    AfterValidator(_ensure_positive),
    PlainSerializer(_serialize_decimal_json, return_type=float, when_used="json"),
]
