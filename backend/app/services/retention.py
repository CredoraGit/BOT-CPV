"""Deletes customer data after 90 days (plan, section 5). The audit log and daily totals stay."""

import logging
from datetime import date, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import ApiCall, Case, CaseStatus
from app.services import daily_stats
from app.services.audit import SYSTEM, AuditAction, record
from app.services.daily_stats import starts_at, today

log = logging.getLogger(__name__)

KEEP_DAYS = 90
# Open cases of this age are shown on the dashboard, so somebody can still finish them.
WARN_DAYS = 80
# Nobody can do anything about a case that waits for the customer's email answer (plan, D15).
NOT_WARNED = (CaseStatus.CPV_SUCCESS, CaseStatus.EMAIL_CPV_SUCCESS, CaseStatus.EMAIL_CPV_SENT)
WARNED = [status for status in CaseStatus if status not in NOT_WARNED]


def deleted_soon():
    """A condition: open cases that are deleted within 10 days."""
    return (Case.inserted_at < starts_at(today() - timedelta(days=WARN_DAYS))) & (
        Case.status.in_(WARNED)
    )


def save_and_delete(db: Session) -> int:
    """Saves the totals of all finished days, then deletes the old ones. The caller commits.

    Both in one transaction and per whole day, so a day is never counted twice or not at all.
    """
    daily_stats.save(db)
    end = starts_at(today() - timedelta(days=KEEP_DAYS))
    # The database deletes everything that belongs to a case: calls, transcripts, emails, history.
    deleted = db.execute(delete(Case).where(Case.inserted_at < end)).rowcount
    # Calls to other systems that do not belong to a case.
    db.execute(delete(ApiCall).where(ApiCall.occurred_at < end))
    if deleted:
        record(
            db,
            SYSTEM,
            AuditAction.CASES_DELETED,
            entity_type="case",
            details={"row_count": deleted, "received_before": end.date().isoformat()},
        )
    return deleted


class Nightly:
    """Works once when the worker starts, and then after every midnight in Dubai."""

    def __init__(self) -> None:
        self.done_on: date | None = None

    def check(self, db: Session) -> None:
        day = today()
        if self.done_on == day:
            return
        deleted = save_and_delete(db)
        db.commit()
        self.done_on = day
        log.info("Daily totals saved. Cases older than %s days deleted: %s", KEEP_DAYS, deleted)
