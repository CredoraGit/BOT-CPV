from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.encryption import EncryptedJson, EncryptedText
from app.models.base import Base


class CaseStatus(StrEnum):
    """Plan, section 1.1. The last two are final."""

    RECEIVED = "RECEIVED"
    DNC_CHECK = "DNC_CHECK"
    BOT_CALL_QUEUED = "BOT_CALL_QUEUED"
    BOT_CALL_IN_PROGRESS = "BOT_CALL_IN_PROGRESS"
    CPV_CALL_FAILED = "CPV_CALL_FAILED"
    EMAIL_CPV_QUEUED = "EMAIL_CPV_QUEUED"
    EMAIL_CPV_SENT = "EMAIL_CPV_SENT"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    TECH_ERROR = "TECH_ERROR"
    CPV_SUCCESS = "CPV_SUCCESS"
    EMAIL_CPV_SUCCESS = "EMAIL_CPV_SUCCESS"
    # The customer asked to be called at another time (plan, section 2.11).
    CALLBACK_SCHEDULED = "CALLBACK_SCHEDULED"


class ReviewReason(StrEnum):
    """Why a person has to look at the case. Later steps add theirs here."""

    INVALID_DATA = "INVALID_DATA"
    CPV_FAILED = "CPV_FAILED"
    NO_EMAIL = "NO_EMAIL"


def _one_of(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(str(value)) for value in values)})"


class Case(Base):
    """One lead. Deleted after 90 days (step 14)."""

    __tablename__ = "cases"
    __table_args__ = (
        # Forms numbers its responses per form, so the same number may exist in other masters.
        UniqueConstraint("cpv_master_id", "submission_id"),
        CheckConstraint(_one_of("status", CaseStatus), name="status"),
        CheckConstraint(
            "(status = 'MANUAL_REVIEW') = (review_reason IS NOT NULL)", name="review_reason"
        ),
        CheckConstraint(
            "(status = 'TECH_ERROR') = (failure_reason IS NOT NULL)", name="failure_reason"
        ),
        Index(
            "ix_cases_next_action_at",
            "next_action_at",
            postgresql_where=text("next_action_at IS NOT NULL"),
        ),
        Index("ix_cases_cpv_master_id_inserted_at", "cpv_master_id", "inserted_at"),
        Index("ix_cases_cpv_master_id_updated_at", "cpv_master_id", "updated_at"),
        Index("ix_cases_updated_at", "updated_at"),
        # The date filter of the case list (plan v2.5).
        Index("ix_cases_cpv_master_id_last_activity_at", "cpv_master_id", "last_activity_at"),
        Index("ix_cases_cpv_master_id_booking_date", "cpv_master_id", "booking_date"),
        # Counts of open cases, for the dashboard and alerts.
        Index("ix_cases_status", "status", "cpv_master_id", "process_id"),
        Index("ix_cases_inserted_at", "inserted_at"),
        Index("ix_cases_search_tokens", "search_tokens", postgresql_using="gin"),
    )

    # The case number on screen is CPV-10001, CPV-10002, ...
    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=True, start=10001), primary_key=True
    )
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"))
    cpv_master_id: Mapped[int] = mapped_column(ForeignKey("cpv_masters.id"))
    submission_id: Mapped[str] = mapped_column(String(100))
    # Field name -> value, as received. All of it is encrypted, masked or not.
    field_values: Mapped[dict[str, str]] = mapped_column(EncryptedJson)
    # Ready to use for calls and emails. Empty when missing or not valid.
    mobile: Mapped[str | None] = mapped_column(EncryptedText)
    email: Mapped[str | None] = mapped_column(EncryptedText)
    status: Mapped[str] = mapped_column(String(30))
    review_reason: Mapped[str | None] = mapped_column(String(30))
    inserted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The last change of status.
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The time of the latest history line (plan v2.5).
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # When the case reached CPV success or an Email CPV result; aging stops there (D27).
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A copy of the Booking date field, not encrypted, so it can be filtered and aged (D28).
    booking_date: Mapped[date | None] = mapped_column(Date)
    # Fingerprints that make the encrypted values searchable (see services/case_search.py).
    search_tokens: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), server_default="{}")

    # When the worker must look at the case again. Empty: nothing happens by itself.
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Failed DNC checks in the current step.
    tries: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    # Why it is a tech error, e.g. DNC_NO_ANSWER or BOT_UNCERTAIN.
    failure_reason: Mapped[str | None] = mapped_column(String(30))
    # Recognises the number without decrypting it.
    mobile_fingerprint: Mapped[str | None] = mapped_column(String(64))
    dnc_status: Mapped[str | None] = mapped_column(String(20))
    # Re-initiating from manual review starts a new round.
    round_no: Mapped[int] = mapped_column(SmallInteger, server_default="1")

    events: Mapped[list["CaseEvent"]] = relationship(
        order_by="CaseEvent.id", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def number(self) -> str:
        return f"CPV-{self.id}"


class CaseEvent(Base):
    """One line of a case's history. Holds field names, never their values."""

    __tablename__ = "case_events"
    __table_args__ = (
        # For the alerts, which look for new tech errors all the time.
        Index(
            "ix_case_events_tech_errors",
            "occurred_at",
            postgresql_where=text("to_status = 'TECH_ERROR' AND from_status <> 'TECH_ERROR'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str | None] = mapped_column(String(30))
    triggered_by: Mapped[str] = mapped_column(String(200))
    details: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))

    # Filled when a person corrected and re-initiated the case.
    edits: Mapped[list["CaseEdit"]] = relationship(
        order_by="CaseEdit.id", cascade="all, delete-orphan", passive_deletes=True
    )
    comment: Mapped["CaseComment | None"] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class CaseEdit(Base):
    """One corrected field. The event holds who did it and when."""

    __tablename__ = "case_edits"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    event_id: Mapped[int] = mapped_column(
        ForeignKey("case_events.id", ondelete="CASCADE"), index=True
    )
    field: Mapped[str] = mapped_column(String(100))
    old_value: Mapped[str] = mapped_column(EncryptedText)
    new_value: Mapped[str] = mapped_column(EncryptedText)


class CaseComment(Base):
    """The answer to "What did you fix?"."""

    __tablename__ = "case_comments"

    event_id: Mapped[int] = mapped_column(
        ForeignKey("case_events.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[str] = mapped_column(EncryptedText)
