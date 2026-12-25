"""SQLAlchemy 2.0 model for the existing `user_account` table.

Database Trigger Notes:
    1. `TRG_USER_ACCOUNT_BI` (BEFORE INSERT on `user_account`) enforces:
       - `UPPER(NEW.UserRole) = 'ADMIN'` requires `NEW.HouseID IS NULL`.
       - `UPPER(NEW.UserRole) IN ('PROSUMER', 'CONSUMER')` requires `NEW.HouseID IS NOT NULL`.
    2. `TRG_USER_ACCOUNT_BU` (BEFORE UPDATE on `user_account`) enforces the same
       role-to-HouseID invariant on updates.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    TIMESTAMP,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.household import Household


class UserAccount(Base):
    """Maps to live MySQL table `user_account`."""

    __tablename__ = "user_account"
    __table_args__ = (
        UniqueConstraint("Email", name="Email"),
        Index("FK_USER_HOUSEHOLD", "HouseID"),
        CheckConstraint(
            "AccountStatus IN ('ACTIVE', 'INACTIVE')",
            name="CHK_ACCOUNT_STATUS",
        ),
        CheckConstraint(
            "UserRole IN ('ADMIN', 'PROSUMER', 'CONSUMER')",
            name="CHK_USER_ROLE",
        ),
    )

    UserID: Mapped[int] = mapped_column(
        "UserID", Integer, primary_key=True, autoincrement=True
    )
    HouseID: Mapped[int | None] = mapped_column(
        "HouseID",
        Integer,
        ForeignKey("household.HouseID", name="FK_USER_HOUSEHOLD", ondelete="RESTRICT"),
        nullable=True,
    )
    Name: Mapped[str] = mapped_column("Name", String(100), nullable=False)
    Email: Mapped[str] = mapped_column("Email", String(150), nullable=False)
    PasswordHash: Mapped[str] = mapped_column("PasswordHash", String(255), nullable=False)
    UserRole: Mapped[str] = mapped_column("UserRole", String(20), nullable=False)
    AccountStatus: Mapped[str | None] = mapped_column(
        "AccountStatus",
        String(20),
        nullable=True,
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
    )
    CreatedAt: Mapped[datetime | None] = mapped_column(
        "CreatedAt",
        TIMESTAMP,
        nullable=True,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    household: Mapped["Household | None"] = relationship(
        "Household",
        back_populates="users",
    )
