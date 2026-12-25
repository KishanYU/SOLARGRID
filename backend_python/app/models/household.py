"""SQLAlchemy 2.0 model for the existing `household` table."""

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.contract import P2PContract
    from app.models.meter import MicrogridMeter
    from app.models.user import UserAccount


class Household(Base):
    """Maps to live MySQL table `household`."""

    __tablename__ = "household"
    __table_args__ = (
        CheckConstraint(
            "Role IN ('PROSUMER', 'CONSUMER', 'BOTH')",
            name="household_chk_1",
        ),
    )

    HouseID: Mapped[int] = mapped_column(
        "HouseID", Integer, primary_key=True, autoincrement=True
    )
    OwnerName: Mapped[str] = mapped_column("OwnerName", String(100), nullable=False)
    Address: Mapped[str] = mapped_column("Address", String(200), nullable=False)
    Role: Mapped[str] = mapped_column("Role", String(20), nullable=False)

    # Relationships configured with passive_deletes so DB ON DELETE CASCADE / RESTRICT rules govern deletions.
    meter: Mapped["MicrogridMeter | None"] = relationship(
        "MicrogridMeter",
        back_populates="household",
        uselist=False,
        passive_deletes=True,
    )
    users: Mapped[list["UserAccount"]] = relationship(
        "UserAccount",
        back_populates="household",
        passive_deletes="all",
    )
    selling_contracts: Mapped[list["P2PContract"]] = relationship(
        "P2PContract",
        foreign_keys="P2PContract.SellerHouseID",
        back_populates="seller_household",
        passive_deletes="all",
    )
    buying_contracts: Mapped[list["P2PContract"]] = relationship(
        "P2PContract",
        foreign_keys="P2PContract.BuyerHouseID",
        back_populates="buyer_household",
        passive_deletes="all",
    )
