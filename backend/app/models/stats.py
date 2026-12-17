from datetime import date

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class DailyStat(Base):
    """Cases received on one day, by the status they ended in. No customer data; kept forever."""

    __tablename__ = "daily_stats"

    # The day in Dubai.
    day: Mapped[date] = mapped_column(primary_key=True)
    process_id: Mapped[int] = mapped_column(ForeignKey("processes.id"))
    cpv_master_id: Mapped[int] = mapped_column(ForeignKey("cpv_masters.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(30), primary_key=True)
    # Of a manual review or tech error, otherwise an empty text.
    reason: Mapped[str] = mapped_column(String(30), primary_key=True)
    cases: Mapped[int]
    dnc_hits: Mapped[int]
    called_cases: Mapped[int]
    calls: Mapped[int]
    answered_calls: Mapped[int]
    connected_calls: Mapped[int]
    # Connected calls with a known length, and their length together.
    timed_calls: Mapped[int]
    call_seconds: Mapped[int] = mapped_column(BigInteger)
