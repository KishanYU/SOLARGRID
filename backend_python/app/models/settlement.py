"""SQLAlchemy 2.0 model for the existing `monthly_settlement` table.

Business Rule Note:
    The database enforces `UnitsTransferred >= 0` and status validity, while
    cumulative non-FAILED `UnitsTransferred <= contract.UnitsAgreed` is enforced
    transactionally in the settlement service layer.
"""

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.contract import P2PContract


class MonthlySettlement(Base):
    """Maps to live MySQL table `monthly_settlement`."""

    __tablename__ = "monthly_settlement"
    __table_args__ = (
        Index("FK_SETTLEMENT_CONTRACT", "ContractID"),
        CheckConstraint("UnitsTransferred >= 0", name="monthly_settlement_chk_1"),
        CheckConstraint(
            "SettlementStatus IN ('PENDING', 'PAID', 'FAILED')",
            name="monthly_settlement_chk_2",
        ),
    )

    SettlementID: Mapped[int] = mapped_column(
        "SettlementID", Integer, primary_key=True, autoincrement=True
    )
    ContractID: Mapped[int | None] = mapped_column(
        "ContractID",
        Integer,
        ForeignKey("p2p_contract.ContractID", name="FK_SETTLEMENT_CONTRACT", ondelete="CASCADE"),
        nullable=True,
    )
    SettlementMonth: Mapped[str] = mapped_column("SettlementMonth", String(20), nullable=False)
    UnitsTransferred: Mapped[Decimal] = mapped_column(
        "UnitsTransferred", Numeric(10, 2), nullable=False
    )
    SettlementStatus: Mapped[str | None] = mapped_column(
        "SettlementStatus",
        String(20),
        nullable=True,
        default="PENDING",
        server_default=text("'PENDING'"),
    )

    contract: Mapped["P2PContract | None"] = relationship(
        "P2PContract",
        back_populates="settlements",
    )
