from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.encryption import EncryptedText
from app.models.base import Base


class Scope(StrEnum):
    """What a key may be used for."""

    CASES = "CASES"
    BOT_RESULT = "BOT_RESULT"


class ApiClient(Base):
    """A system that may call us, such as Power Automate. Created by a server command."""

    __tablename__ = "api_clients"
    __table_args__ = (
        CheckConstraint("scope IN ('CASES', 'BOT_RESULT')", name="scope"),
        # A disabled client's name can be used again, e.g. when its key is replaced.
        Index("uq_api_clients_active_name", "name", unique=True, postgresql_where="is_active"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    scope: Mapped[str] = mapped_column(String(20))
    # Only a hash is stored. The first characters help IT to recognise a key.
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_prefix: Mapped[str] = mapped_column(String(12))
    # Empty means no restriction.
    allowed_process_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), server_default="{}")
    allowed_ips: Mapped[list[str]] = mapped_column(ARRAY(String(50)), server_default="{}")
    is_active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Api(StrEnum):
    EMAIL_TEST = "EMAIL_TEST"
    INBOUND_CASE = "INBOUND_CASE"
    DNC_TOKEN = "DNC_TOKEN"  # noqa: S105
    DNC_CHECK = "DNC_CHECK"
    BOT_CALL = "BOT_CALL"
    BOT_RESULT = "BOT_RESULT"
    EMAIL_CPV = "EMAIL_CPV"


class ApiCall(Base):
    """One call to or from another system. Never store keys or full customer data here."""

    __tablename__ = "api_call_log"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    api: Mapped[str] = mapped_column(String(20))
    # For calls to us. Empty when the key was wrong.
    api_client_id: Mapped[int | None] = mapped_column(ForeignKey("api_clients.id"))
    process_id: Mapped[int | None] = mapped_column(ForeignKey("processes.id"))
    case_id: Mapped[int | None] = mapped_column(
        ForeignKey("cases.id", ondelete="CASCADE"), index=True
    )
    endpoint: Mapped[str] = mapped_column(String(2000))
    # Empty when the server gave no answer.
    http_status: Mapped[int | None]
    duration_ms: Mapped[int] = mapped_column(Integer)
    request: Mapped[str] = mapped_column(EncryptedText)
    response: Mapped[str] = mapped_column(EncryptedText)
