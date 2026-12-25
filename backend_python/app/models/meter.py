"""SQLAlchemy 2.0 model for the existing `microgrid_meter` table."""

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.energy import EnergyConsumption, EnergyGeneration
    from app.models.household import Household


class MicrogridMeter(Base):
    """Maps to live MySQL table `microgrid_meter`."""

    __tablename__ = "microgrid_meter"
    __table_args__ = (
        UniqueConstraint("MeterNumber", name="MeterNumber"),
        UniqueConstraint("HouseID", name="UQ_METER_HOUSEHOLD"),
        CheckConstraint(
            "MeterStatus IN ('ACTIVE', 'INACTIVE', 'MAINTENANCE')",
            name="microgrid_meter_chk_1",
        ),
    )

    MeterID: Mapped[int] = mapped_column(
        "MeterID", Integer, primary_key=True, autoincrement=True
    )
    HouseID: Mapped[int | None] = mapped_column(
        "HouseID",
        Integer,
        ForeignKey("household.HouseID", name="FK_METER_HOUSEHOLD", ondelete="CASCADE"),
        nullable=True,
    )
    MeterNumber: Mapped[str] = mapped_column("MeterNumber", String(30), nullable=False)
    InstallationDate: Mapped[date] = mapped_column("InstallationDate", Date, nullable=False)
    MeterStatus: Mapped[str | None] = mapped_column(
        "MeterStatus",
        String(20),
        nullable=True,
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
    )

    household: Mapped["Household | None"] = relationship(
        "Household",
        back_populates="meter",
    )
    generations: Mapped[list["EnergyGeneration"]] = relationship(
        "EnergyGeneration",
        back_populates="meter",
        passive_deletes=True,
    )
    consumptions: Mapped[list["EnergyConsumption"]] = relationship(
        "EnergyConsumption",
        back_populates="meter",
        passive_deletes=True,
    )
