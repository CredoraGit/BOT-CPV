import uuid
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

from app.core.encryption import EncryptedText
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
    # Accepted, but the result did not come in time: a tech error.
    NO_RESULT = "NO_RESULT"
    # The same, but taken as a call that nobody answered (plan, D32).
    ASSUMED = "ASSUMED"
    # The result arrived in time and was used.
    DONE = "DONE"


class CallOutcome(StrEnum):
    CONNECTED = "CONNECTED"
    NO_ANSWER = "NO_ANSWER"
    BUSY = "BUSY"


class Disposition(StrEnum):
    """Plan, section 2.10. The calling system's own words are in app/integrations/bot_result.py."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    # The customer asked to be called at another time.
    CALLBACK = "CALLBACK"
    NOT_SUCCESSFUL = "NOT_SUCCESSFUL"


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
        Index("ix_bot_call_attempts_requested_at", "requested_at"),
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

    # Filled in when a result arrives, also when it is too late to be used.
    result_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Empty when the calling system sent a word we do not know.
    call_outcome: Mapped[str | None] = mapped_column(String(20))
    disposition: Mapped[str | None] = mapped_column(String(20))
    failure_reason: Mapped[str | None] = mapped_column(EncryptedText)
    duration_seconds: Mapped[int | None]
    # When the customer asked to be called again, and what they said about it.
    callback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    callback_note: Mapped[str | None] = mapped_column(EncryptedText)
    # This call was the customer's callback, so calling hours and the limit did not apply.
    customer_requested: Mapped[bool] = mapped_column(server_default=text("false"))


class Transcript(Base):
    """Kept apart from the attempts, because it is large and rarely needed."""

    __tablename__ = "transcripts"

    bot_call_attempt_id: Mapped[int] = mapped_column(
        ForeignKey("bot_call_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[str] = mapped_column(EncryptedText)


class EmailState(StrEnum):
    # Saved before the request is sent, so a restart can never cause a second email.
    SENDING = "SENDING"
    SENT = "SENT"
    # No usable answer: the email may or may not have been sent.
    UNCERTAIN = "UNCERTAIN"
    # Certainly no email.
    NOT_SENT = "NOT_SENT"


class EmailAttempt(Base):
    __tablename__ = "email_attempts"
    __table_args__ = (
        Index(
            "uq_email_attempts_one_per_round",
            "case_id",
            "round_no",
            unique=True,
            postgresql_where=text("state IN ('SENDING', 'SENT')"),
        ),
    )

    # Sent as {{attempt_id}}. The customer's answer can be matched with it later (plan, D15).
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    round_no: Mapped[int] = mapped_column(SmallInteger)
    email: Mapped[str] = mapped_column(EncryptedText)
    state: Mapped[str] = mapped_column(String(20))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
