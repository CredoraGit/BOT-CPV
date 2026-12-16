from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.encryption import EncryptedText
from app.models.base import Base


class Role(StrEnum):
    ADMIN = "ADMIN"
    USER = "USER"


class Process(Base):
    """One bank process, e.g. ENBD. Its settings are added in step 4."""

    __tablename__ = "processes"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_active: Mapped[bool] = mapped_column(server_default="true")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('ADMIN', 'USER')", name="role"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("NOT mfa_enabled OR mfa_secret IS NOT NULL", name="mfa_secret"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    description: Mapped[str] = mapped_column(String(500), server_default="")
    role: Mapped[str] = mapped_column(String(10))
    is_active: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    password_hash: Mapped[str] = mapped_column(String(200))
    must_change_password: Mapped[bool]
    temp_password_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    mfa_secret: Mapped[str | None] = mapped_column(EncryptedText)
    mfa_enabled: Mapped[bool] = mapped_column(server_default="false")
    # Time slot of the last accepted code, so a code can never be used twice.
    mfa_last_slot: Mapped[int | None] = mapped_column(BigInteger)

    failed_logins: Mapped[int] = mapped_column(server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    access: Mapped[list["UserProcessAccess"]] = relationship(cascade="all, delete-orphan")


class UserProcessAccess(Base):
    """Which processes a normal user may see. Admins see all and have no rows here."""

    __tablename__ = "user_process_access"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"), primary_key=True)
    can_view_masked: Mapped[bool] = mapped_column(server_default="false")

    process: Mapped[Process] = relationship()


class UserSession(Base):
    """A signed-in browser, or one that is still part-way through signing in."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Only a hash is stored, so a copy of the database cannot be used to take over a session.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    mfa_verified: Mapped[bool] = mapped_column(server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    user: Mapped[User] = relationship()
