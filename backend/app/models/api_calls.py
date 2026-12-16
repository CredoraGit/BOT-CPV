from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.encryption import EncryptedText
from app.models.base import Base


class Api(StrEnum):
    EMAIL_TEST = "EMAIL_TEST"


class ApiCall(Base):
    """One call to another company's server. Never store keys or full customer data here."""

    __tablename__ = "api_call_log"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    api: Mapped[str] = mapped_column(String(20))
    process_id: Mapped[int | None] = mapped_column(ForeignKey("processes.id"))
    endpoint: Mapped[str] = mapped_column(String(2000))
    # Empty when the server gave no answer.
    http_status: Mapped[int | None]
    duration_ms: Mapped[int] = mapped_column(Integer)
    request: Mapped[str] = mapped_column(EncryptedText)
    response: Mapped[str] = mapped_column(EncryptedText)
