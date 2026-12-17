"""Totals per day, kept after the cases themselves are deleted. They hold no customer data.

Cases are always deleted per whole day (Dubai time). So a day is either counted from its cases, or
from its saved totals, never from both.
"""

import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import ColumnElement, Date, Select, cast, delete, func, insert, select
from sqlalchemy.orm import Session

from app.core import clock
from app.models import AttemptState, BotCallAttempt, CallOutcome, Case, DailyStat, DncResult

log = logging.getLogger(__name__)


def today() -> date:
    return clock.start_of_today().date()


def starts_at(day: date) -> datetime:
    return datetime.combine(day, time(), clock.GST)


def day_of(column) -> ColumnElement[date]:
    return cast(func.timezone("Asia/Dubai", column), Date)


def first_day_with_cases(db: Session) -> date:
    """Days before this one only have saved totals."""
    first = db.scalar(select(func.min(Case.inserted_at)))
    return first.astimezone(clock.GST).date() if first else today()


_CONNECTED = BotCallAttempt.call_outcome == CallOutcome.CONNECTED
CALL_TOTALS = {
    "calls": func.count(),
    # The calling system told us how it went.
    "answered_calls": func.count(BotCallAttempt.call_outcome),
    "connected_calls": func.count().filter(_CONNECTED),
    "timed_calls": func.count(BotCallAttempt.duration_seconds).filter(_CONNECTED),
    "call_seconds": func.coalesce(func.sum(BotCallAttempt.duration_seconds).filter(_CONNECTED), 0),
}
# A call that certainly did not happen is not a call.
PLACED = BotCallAttempt.state != AttemptState.NOT_PLACED


def _totals(before: date) -> Select:
    """In the order of the columns of DailyStat."""
    per_case = (
        select(
            BotCallAttempt.case_id,
            *(total.label(name) for name, total in CALL_TOTALS.items()),
        )
        .where(PLACED)
        .group_by(BotCallAttempt.case_id)
        .subquery()
    )
    day = day_of(Case.inserted_at).label("day")
    reason = func.coalesce(Case.review_reason, Case.failure_reason, "").label("reason")
    return (
        select(
            day,
            Case.process_id,
            Case.cpv_master_id,
            Case.status,
            reason,
            func.count(),
            func.count().filter(Case.dnc_status == DncResult.LISTED),
            func.count(per_case.c.case_id),
            *(func.coalesce(func.sum(per_case.c[name]), 0) for name in CALL_TOTALS),
        )
        .outerjoin(per_case, per_case.c.case_id == Case.id)
        .where(Case.inserted_at < starts_at(before))
        .group_by(day, Case.process_id, Case.cpv_master_id, Case.status, reason)
    )


COLUMNS = (
    "day",
    "process_id",
    "cpv_master_id",
    "status",
    "reason",
    "cases",
    "dnc_hits",
    "called_cases",
    *CALL_TOTALS,
)


def save(db: Session) -> None:
    """Saves all finished days that still have cases, because old cases can still change.

    The caller commits.
    """
    # Two workers must not save at the same time.
    db.execute(select(func.pg_advisory_xact_lock(3, 0)))
    first, end = first_day_with_cases(db), today()
    db.execute(delete(DailyStat).where(DailyStat.day >= first, DailyStat.day < end))
    db.execute(insert(DailyStat).from_select(COLUMNS, _totals(end)))


class Nightly:
    """Saves once when the worker starts, and then after every midnight."""

    def __init__(self) -> None:
        self.saved_on: date | None = None

    def check(self, db: Session) -> None:
        if self.saved_on == today():
            return
        day = today()
        save(db)
        db.commit()
        self.saved_on = day
        log.info("Daily totals saved up to %s", day - timedelta(days=1))
