from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Alert(Base):
    """One outage of one API. IT gets one email about it, however many cases it stops."""

    __tablename__ = "alerts"
    __table_args__ = (
        Index("uq_alerts_open", "api", unique=True, postgresql_where=text("resolved_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    # DNC, BOT or EMAIL
    api: Mapped[str] = mapped_column(String(20))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    tried_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when nothing went wrong for an hour. The next error is a new outage.
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
