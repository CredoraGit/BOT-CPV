from datetime import datetime, time
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.encryption import EncryptedText
from app.models.base import Base


class FieldType(StrEnum):
    """Tells the system which field is which, because Admins may name fields freely."""

    TEXT = "TEXT"
    MOBILE = "MOBILE"
    EMAIL = "EMAIL"
    CUSTOMER_NAME = "CUSTOMER_NAME"
    REFERENCE = "REFERENCE"
    # Aging is counted from it (plan v2.5, D24). Arrives as YYYY-MM-DD.
    BOOKING_DATE = "BOOKING_DATE"


class Process(Base):
    """One bank process, e.g. ENBD, with its calling rules."""

    __tablename__ = "processes"
    __table_args__ = (
        CheckConstraint("retry_count BETWEEN 0 AND 2", name="retry_count"),
        CheckConstraint("retry_gap_minutes BETWEEN 5 AND 1440", name="retry_gap"),
        CheckConstraint("calling_days <@ ARRAY[1,2,3,4,5,6,7]::smallint[]", name="calling_days"),
        CheckConstraint("calling_from < calling_to", name="calling_hours"),
        Index("uq_processes_name_lower", func.lower(text("name")), unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), server_default="")
    is_active: Mapped[bool] = mapped_column(server_default="true")
    dnc_enabled: Mapped[bool] = mapped_column(server_default="true")
    retry_count: Mapped[int] = mapped_column(SmallInteger, server_default="2")
    retry_gap_minutes: Mapped[int] = mapped_column(SmallInteger, server_default="60")
    # Days as 1 = Monday to 7 = Sunday. No days means "Not set": no calls are placed.
    calling_days: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger), server_default="{}")
    # Gulf Standard Time.
    calling_from: Mapped[time] = mapped_column(Time, server_default="09:00")
    calling_to: Mapped[time] = mapped_column(Time, server_default="18:00")
    # "process_id" in the calling system.
    bot_process_id: Mapped[int | None]

    email_api: Mapped["EmailApi | None"] = relationship(cascade="all, delete-orphan")
    masters: Mapped[list["CpvMaster"]] = relationship(
        back_populates="process", order_by="CpvMaster.name"
    )


class EmailApi(Base):
    """The Email CPV request of a process. There is at most one."""

    __tablename__ = "process_apis"

    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), server_default="")
    raw_request: Mapped[str] = mapped_column(EncryptedText)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None]


class CpvMaster(Base):
    """The set of case fields for one product, e.g. ENBD Cards."""

    __tablename__ = "cpv_masters"
    __table_args__ = (
        Index("uq_cpv_masters_name_lower", "process_id", func.lower(text("name")), unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"))
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), server_default="")
    is_active: Mapped[bool] = mapped_column(server_default="true")

    # "campaign_id" and "file_name" in the calling system.
    bot_campaign_id: Mapped[int | None]
    bot_file_name: Mapped[str | None] = mapped_column(String(255))
    # Names of the fields that fill these values of a call.
    bot_card_name_field: Mapped[str | None] = mapped_column(String(100))
    bot_sales_agent_field: Mapped[str | None] = mapped_column(String(100))
    bot_agent_code_field: Mapped[str | None] = mapped_column(String(100))

    process: Mapped[Process] = relationship(back_populates="masters")
    all_fields: Mapped[list["CpvMasterField"]] = relationship(
        order_by="CpvMasterField.sort_order", cascade="all, delete-orphan"
    )

    @property
    def fields(self) -> list["CpvMasterField"]:
        return sorted(
            (field for field in self.all_fields if not field.is_removed),
            key=lambda field: field.sort_order,
        )


class CpvMasterField(Base):
    """Removed fields are kept, because older cases still have values for them."""

    __tablename__ = "cpv_master_fields"
    __table_args__ = (
        UniqueConstraint("cpv_master_id", "name"),
        CheckConstraint(
            "field_type IN ('TEXT', 'MOBILE', 'EMAIL', 'CUSTOMER_NAME', 'REFERENCE', "
            "'BOOKING_DATE')",
            name="field_type",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    cpv_master_id: Mapped[int] = mapped_column(ForeignKey("cpv_masters.id"))
    name: Mapped[str] = mapped_column(String(100))
    field_type: Mapped[str] = mapped_column(String(20))
    is_masked: Mapped[bool]
    sort_order: Mapped[int] = mapped_column(SmallInteger)
    is_removed: Mapped[bool] = mapped_column(server_default="false")
