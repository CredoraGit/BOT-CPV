"""The only place where a case gets its status, so every change is in the case history."""

from app.core import clock
from app.models import Case, CaseEvent, CaseStatus, ReviewReason
from app.services.audit import Actor

# Every other move is refused. Step 7 adds the rest of the plan's flow.
ALLOWED: dict[CaseStatus | None, set[CaseStatus]] = {
    None: {CaseStatus.RECEIVED},
    CaseStatus.RECEIVED: {CaseStatus.MANUAL_REVIEW},
}


def move(
    case: Case,
    to: CaseStatus,
    actor: Actor,
    *,
    reason: ReviewReason | None = None,
    details: dict | None = None,
) -> None:
    current = CaseStatus(case.status) if case.status else None
    if to not in ALLOWED.get(current, set()):
        raise ValueError(f"A case cannot move from {current} to {to}")
    case.status = to
    case.review_reason = reason
    case.events.append(
        CaseEvent(
            occurred_at=clock.now(),
            from_status=current,
            to_status=to,
            reason=reason,
            triggered_by=actor.name,
            details=details,
        )
    )
