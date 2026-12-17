from datetime import datetime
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
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DncResult(StrEnum):
    LISTED = "LISTED"
    NOT_LISTED = "NOT_LISTED"
    # The operator does not know the number. Calling is allowed (plan, D11).
    NO_DATA = "NO_DATA"


class DncCheck(Base):
    """A clear answer of the DNC service. Failed checks are only in the API call log."""

    __tablename__ = "dnc_checks"
    __table_args__ = (
        Index("ix_dnc_checks_mobile_fingerprint_checked_at", "mobile_fingerprint", "checked_at"),
        CheckConstraint("result IN ('LISTED', 'NOT_LISTED', 'NO_DATA')", name="result"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    mobile_fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[str] = mapped_column(String(20))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AttemptState(StrEnum):
    # Saved before the calling system is contacted, so a restart can never hide a call.
    REQUESTING = "REQUESTING"
    # The calling system accepted it. We wait for the result.
    WAITING = "WAITING"
    # No usable answer: the customer may or may not have been called.
    UNCERTAIN = "UNCERTAIN"
    # Certainly no call. Does not count towards the limit.
    NOT_PLACED = "NOT_PLACED"
    # Accepted, but the result never came.
    NO_RESULT = "NO_RESULT"


OPEN_STATES = (AttemptState.REQUESTING, AttemptState.WAITING)


class BotCallAttempt(Base):
    __tablename__ = "bot_call_attempts"
    __table_args__ = (
        UniqueConstraint("case_id", "round_no", "attempt_no"),
        # One open call per number: results can only be matched by number (plan, D13).
        Index(
            "uq_bot_call_attempts_open_number",
            "mobile_fingerprint",
            unique=True,
            postgresql_where=text("state IN ('REQUESTING', 'WAITING')"),
        ),
        Index("ix_bot_call_attempts_mobile_requested", "mobile_fingerprint", "requested_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"))
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"))
    round_no: Mapped[int] = mapped_column(SmallInteger)
    attempt_no: Mapped[int] = mapped_column(SmallInteger)
    mobile_fingerprint: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20))
    # "id" in the calling system's answer. It belongs to the number, not to this one call.
    vendor_record_id: Mapped[str | None] = mapped_column(String(100))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
