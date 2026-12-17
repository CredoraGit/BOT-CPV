"""What happens to a case when the result of its call arrives (plan, sections 2.2 and 2.4)."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.encryption import fingerprint
from app.core.errors import RequestRefused
from app.core.settings import get_settings
from app.integrations.bot_result import BotResult
from app.models import (
    OPEN_STATES,
    ApiClient,
    AttemptState,
    BotCallAttempt,
    CallOutcome,
    Case,
    CaseEvent,
    CaseStatus,
    Disposition,
    Process,
    ReviewReason,
    Transcript,
)
from app.services.api_clients import actor_of
from app.services.audit import Actor
from app.workflow.calling_hours import next_opening
from app.workflow.engine import calls_made, lock_case, tech_error
from app.workflow.status import move

# The clocks of two systems are never exactly the same.
CLOCK_DIFFERENCE = timedelta(minutes=2)


def receive(db: Session, client: ApiClient, result: BotResult) -> Case:
    """The caller commits."""
    attempt = _find_attempt(db, client, result)
    case = lock_case(db, attempt.case_id)
    # Read again after locking: the same result may be arriving twice at this moment.
    db.refresh(attempt, with_for_update=True)
    if attempt.result_at is not None:
        raise RequestRefused(409, "The result of this call was already received.")

    attempt.result_at = clock.now()
    attempt.vendor_record_id = result.record_id
    attempt.call_outcome = result.outcome
    attempt.disposition = result.disposition
    attempt.failure_reason = result.failure_reason or None
    attempt.duration_seconds = result.duration_seconds
    if result.transcript:
        db.add(Transcript(bot_call_attempt_id=attempt.id, content=result.transcript))

    actor = actor_of(client)
    if attempt.state in OPEN_STATES and case.status == CaseStatus.BOT_CALL_IN_PROGRESS:
        attempt.state = AttemptState.DONE
        apply_result(db, case, attempt, actor)
    else:
        _keep_in_history(case, attempt, actor)
    return case


def _find_attempt(db: Session, client: ApiClient, result: BotResult) -> BotCallAttempt:
    """The calling system cannot return our own attempt number (plan, D13).

    Its id belongs to the phone number, so the time of the call decides which call is meant.
    """
    longest = timedelta(minutes=get_settings().bot_result_minutes)
    attempts = db.scalars(
        select(BotCallAttempt).where(
            BotCallAttempt.mobile_fingerprint == fingerprint("mobile", result.mobile),
            BotCallAttempt.state != AttemptState.NOT_PLACED,
            BotCallAttempt.requested_at >= result.called_at - longest,
            BotCallAttempt.requested_at <= result.called_at + CLOCK_DIFFERENCE,
        )
    )
    attempt = min(
        attempts, key=lambda a: (abs(a.requested_at - result.called_at), -a.id), default=None
    )
    if (
        attempt is None
        or attempt.vendor_record_id not in (None, result.record_id)
        or (client.allowed_process_ids and attempt.process_id not in client.allowed_process_ids)
    ):
        raise RequestRefused(404, "We did not request a call with this id, number and time.")
    return attempt


def is_clear(attempt: BotCallAttempt) -> bool:
    """False for a word we do not know, or a contradiction such as "busy" and "verified"."""
    if attempt.disposition == Disposition.NOT_SUCCESSFUL:
        return attempt.call_outcome is not None
    return attempt.disposition is not None and attempt.call_outcome == CallOutcome.CONNECTED


def apply_result(db: Session, case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    details = {"attempt": attempt.attempt_no}
    case.next_action_at = None
    if not is_clear(attempt):
        tech_error(case, "BOT_UNKNOWN_RESULT", actor)
    elif attempt.disposition == Disposition.SUCCESS:
        move(case, CaseStatus.CPV_SUCCESS, actor, details=details)
    elif attempt.disposition == Disposition.FAILED:
        reason = ReviewReason.CPV_FAILED
        move(case, CaseStatus.MANUAL_REVIEW, actor, reason=reason, details=details)
    else:
        _retry_or_email(db, case, attempt, actor)


def _retry_or_email(db: Session, case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    process = db.get_one(Process, case.process_id, populate_existing=True)
    db.flush()
    retry = calls_made(db, case) < 1 + process.retry_count
    to = CaseStatus.CPV_CALL_FAILED if retry else CaseStatus.EMAIL_CPV_QUEUED
    details = {"attempt": attempt.attempt_no}
    move(case, to, actor, reason=attempt.call_outcome, details=details)
    case.next_action_at = clock.now()
    if retry:
        due = clock.now() + timedelta(minutes=process.retry_gap_minutes)
        case.next_action_at = next_opening(process, due) or due


def _keep_in_history(case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    """The case went on without this result, so its status does not change."""
    case.events.append(
        CaseEvent(
            occurred_at=clock.now(),
            from_status=case.status,
            to_status=case.status,
            reason="LATE_RESULT",
            triggered_by=actor.name,
            details={
                "attempt": attempt.attempt_no,
                "call_outcome": attempt.call_outcome,
                "disposition": attempt.disposition,
            },
        )
    )
