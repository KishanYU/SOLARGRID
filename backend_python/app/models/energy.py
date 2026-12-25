"""SQLAlchemy 2.0 models for `energy_generation` and `energy_consumption` tables."""

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.meter import MicrogridMeter


class EnergyGeneration(Base):
    """Maps to live MySQL table `energy_generation`."""

    __tablename__ = "energy_generation"
    __table_args__ = (
        Index("FK_GENERATION_METER", "MeterID"),
        CheckConstraint("UnitsGenerated >= 0", name="energy_generation_chk_1"),
    )

    GenerationID: Mapped[int] = mapped_column(
        "GenerationID", Integer, primary_key=True, autoincrement=True
    )
    MeterID: Mapped[int | None] = mapped_column(
        "MeterID",
        Integer,
        ForeignKey("microgrid_meter.MeterID", name="FK_GENERATION_METER", ondelete="CASCADE"),
        nullable=True,
    )
    GenerationDate: Mapped[date] = mapped_column("GenerationDate", Date, nullable=False)
    UnitsGenerated: Mapped[Decimal] = mapped_column(
        "UnitsGenerated", Numeric(10, 2), nullable=False
    )

    meter: Mapped["MicrogridMeter | None"] = relationship(
        "MicrogridMeter",
        back_populates="generations",
    )


class EnergyConsumption(Base):
    """Maps to live MySQL table `energy_consumption`."""

    __tablename__ = "energy_consumption"
    __table_args__ = (
        Index("FK_CONSUMPTION_METER", "MeterID"),
        CheckConstraint("UnitsConsumed >= 0", name="energy_consumption_chk_1"),
    )

    ConsumptionID: Mapped[int] = mapped_column(
        "ConsumptionID", Integer, primary_key=True, autoincrement=True
    )
    MeterID: Mapped[int | None] = mapped_column(
        "MeterID",
        Integer,
        ForeignKey("microgrid_meter.MeterID", name="FK_CONSUMPTION_METER", ondelete="CASCADE"),
        nullable=True,
    )
    ConsumptionDate: Mapped[date] = mapped_column("ConsumptionDate", Date, nullable=False)
    UnitsConsumed: Mapped[Decimal] = mapped_column(
        "UnitsConsumed", Numeric(10, 2), nullable=False
    )

    meter: Mapped["MicrogridMeter | None"] = relationship(
        "MicrogridMeter",
        back_populates="consumptions",
    )
