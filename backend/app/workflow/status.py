"""The only place where a case gets its status, so every change is in the case history."""

from app.core import clock
from app.models import Case, CaseEvent, CaseStatus, ReviewReason
from app.services.audit import Actor

S = CaseStatus
# Every other move is refused. Phase 2 adds email results.
# Where a call result can take a case.
RESULTS = {S.CPV_SUCCESS, S.MANUAL_REVIEW, S.CALLBACK_SCHEDULED, S.TECH_ERROR}
ALLOWED: dict[CaseStatus | None, set[CaseStatus]] = {
    None: {S.RECEIVED},
    # Any open step can become a tech error after a backup was restored.
    S.RECEIVED: {S.MANUAL_REVIEW, S.DNC_CHECK, S.BOT_CALL_QUEUED, S.TECH_ERROR},
    S.DNC_CHECK: {S.BOT_CALL_QUEUED, S.EMAIL_CPV_QUEUED, S.TECH_ERROR},
    # From these three also by a result that came after we stopped waiting (plan, A28).
    S.BOT_CALL_QUEUED: {S.BOT_CALL_IN_PROGRESS, S.EMAIL_CPV_QUEUED} | RESULTS,
    S.BOT_CALL_IN_PROGRESS: {S.CPV_CALL_FAILED, S.EMAIL_CPV_QUEUED} | RESULTS,
    S.CPV_CALL_FAILED: {S.BOT_CALL_QUEUED} | RESULTS,
    # At the time the customer asked for (plan, section 2.11).
    S.CALLBACK_SCHEDULED: {S.BOT_CALL_QUEUED, S.TECH_ERROR},
    S.EMAIL_CPV_QUEUED: {S.EMAIL_CPV_SENT} | RESULTS,
    # Corrected and re-initiated by a person.
    S.MANUAL_REVIEW: {S.DNC_CHECK, S.BOT_CALL_QUEUED},
    # Restarted by an Admin: the failed step again, or the late call result is used after all.
    S.TECH_ERROR: {
        S.DNC_CHECK,
        S.BOT_CALL_QUEUED,
        S.EMAIL_CPV_QUEUED,
        S.CPV_SUCCESS,
        S.CPV_CALL_FAILED,
        S.CALLBACK_SCHEDULED,
        S.MANUAL_REVIEW,
    },
}


# Aging stops when a case reaches one of these (plan v2.5, D27).
FINISHED = frozenset({S.CPV_SUCCESS, S.EMAIL_CPV_SENT, S.EMAIL_CPV_SUCCESS})


def move(
    case: Case,
    to: CaseStatus,
    actor: Actor,
    *,
    reason: str | None = None,
    details: dict | None = None,
) -> CaseEvent:
    """`reason` is needed for MANUAL_REVIEW (a ReviewReason) and TECH_ERROR."""
    current = CaseStatus(case.status) if case.status else None
    if to not in ALLOWED.get(current, set()):
        raise ValueError(f"A case cannot move from {current} to {to}")
    case.status = to
    case.review_reason = ReviewReason(reason) if to is S.MANUAL_REVIEW else None
    case.failure_reason = reason if to is S.TECH_ERROR else None
    case.tries = 0
    case.updated_at = case.last_activity_at = clock.now()
    if to not in FINISHED:
        case.finished_at = None
    elif case.finished_at is None or current not in FINISHED:
        case.finished_at = case.updated_at
    event = CaseEvent(
        occurred_at=case.updated_at,
        from_status=current,
        to_status=to,
        reason=reason,
        triggered_by=actor.name,
        details=details,
    )
    case.events.append(event)
    return event
