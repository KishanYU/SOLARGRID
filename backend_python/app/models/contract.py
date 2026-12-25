"""SQLAlchemy 2.0 model for the existing `p2p_contract` table.

Database Trigger Note:
    `CHECK_SELLER` (BEFORE INSERT on `p2p_contract`) enforces that `NEW.SellerHouseID`
    belongs to a household with `Role IN ('PROSUMER', 'BOTH')` and an `ACTIVE` row
    in `microgrid_meter`. Because `CHECK_SELLER` only runs on INSERT, contract updates
    changing seller or status must enforce equivalent validation in the service layer.
"""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.household import Household
    from app.models.settlement import MonthlySettlement


class P2PContract(Base):
    """Maps to live MySQL table `p2p_contract`."""

    __tablename__ = "p2p_contract"
    __table_args__ = (
        Index("FK_CONTRACT_SELLER", "SellerHouseID"),
        Index("FK_CONTRACT_BUYER", "BuyerHouseID"),
        CheckConstraint(
            "SellerHouseID <> BuyerHouseID",
            name="CHK_DIFFERENT_HOUSES",
        ),
        CheckConstraint("UnitsAgreed > 0", name="p2p_contract_chk_1"),
        CheckConstraint("PricePerUnit > 0", name="p2p_contract_chk_2"),
        CheckConstraint(
            "ContractStatus IN ('ACTIVE', 'COMPLETED', 'CANCELLED')",
            name="p2p_contract_chk_3",
        ),
    )

    ContractID: Mapped[int] = mapped_column(
        "ContractID", Integer, primary_key=True, autoincrement=True
    )
    SellerHouseID: Mapped[int | None] = mapped_column(
        "SellerHouseID",
        Integer,
        ForeignKey("household.HouseID", name="FK_CONTRACT_SELLER", ondelete="RESTRICT"),
        nullable=True,
    )
    BuyerHouseID: Mapped[int | None] = mapped_column(
        "BuyerHouseID",
        Integer,
        ForeignKey("household.HouseID", name="FK_CONTRACT_BUYER", ondelete="RESTRICT"),
        nullable=True,
    )
    ContractDate: Mapped[date] = mapped_column("ContractDate", Date, nullable=False)
    UnitsAgreed: Mapped[Decimal] = mapped_column(
        "UnitsAgreed", Numeric(10, 2), nullable=False
    )
    PricePerUnit: Mapped[Decimal] = mapped_column(
        "PricePerUnit", Numeric(10, 2), nullable=False
    )
    ContractStatus: Mapped[str | None] = mapped_column(
        "ContractStatus",
        String(20),
        nullable=True,
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
    )

    seller_household: Mapped["Household | None"] = relationship(
        "Household",
        foreign_keys=[SellerHouseID],
        back_populates="selling_contracts",
    )
    buyer_household: Mapped["Household | None"] = relationship(
        "Household",
        foreign_keys=[BuyerHouseID],
        back_populates="buying_contracts",
    )
    settlements: Mapped[list["MonthlySettlement"]] = relationship(
        "MonthlySettlement",
        back_populates="contract",
        passive_deletes=True,
    )
