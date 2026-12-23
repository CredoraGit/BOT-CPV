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
    EmailAttempt,
    Process,
    ReviewReason,
    Transcript,
)
from app.services.api_clients import actor_of
from app.services.audit import Actor
from app.workflow.engine import calls_made, lock_case, retry_or_email, tech_error
from app.workflow.status import move

# The clocks of two systems are never exactly the same.
CLOCK_DIFFERENCE = timedelta(minutes=2)
# Saved when the calling system sent an outcome we do not know.
UNKNOWN_OUTCOME = "UNKNOWN"
# After a call without a result, the next call or email has not started yet.
NOT_STARTED = (CaseStatus.CPV_CALL_FAILED, CaseStatus.BOT_CALL_QUEUED, CaseStatus.EMAIL_CPV_QUEUED)


def receive(db: Session, client: ApiClient, result: BotResult) -> Case:
    """The caller commits."""
    attempt = _find_attempt(db, client, result)
    case = lock_case(db, attempt.case_id)
    # Read again after locking: the same result may be arriving twice at this moment.
    db.refresh(attempt, with_for_update=True)
    if attempt.result_at is not None:
        raise RequestRefused(409, "The result of this call was already received.")

    attempt.result_at = clock.now()
    attempt.call_outcome = result.outcome or (UNKNOWN_OUTCOME if result.sent_outcome else None)
    attempt.disposition = result.disposition
    attempt.failure_reason = result.failure_reason or None
    attempt.duration_seconds = result.duration_seconds
    attempt.callback_at = result.callback_at
    attempt.callback_note = result.callback_note or None
    if result.transcript:
        db.add(Transcript(bot_call_attempt_id=attempt.id, content=result.transcript))

    actor = actor_of(client)
    waiting = attempt.state in OPEN_STATES and case.status == CaseStatus.BOT_CALL_IN_PROGRESS
    if waiting or _is_in_time_after_all(db, case, attempt):
        attempt.state = AttemptState.DONE
        apply_result(db, case, attempt, actor)
    else:
        _keep_in_history(case, attempt, actor)
    return case


def _find_attempt(db: Session, client: ApiClient, result: BotResult) -> BotCallAttempt:
    """The vendor sends back our case number and the customer's number (plan, D23).

    A case has one open call at a time. Its calls are told apart by the time of the call;
    without that time (plan, D18) it is the case's latest call.
    """
    called_at = result.called_at or clock.now()
    longest = timedelta(minutes=get_settings().bot_result_minutes)
    attempts = db.scalars(
        select(BotCallAttempt).where(
            BotCallAttempt.case_id == result.case_id,
            BotCallAttempt.mobile_fingerprint == fingerprint("mobile", result.mobile),
            BotCallAttempt.state != AttemptState.NOT_PLACED,
            BotCallAttempt.requested_at >= called_at - longest,
            BotCallAttempt.requested_at <= called_at + CLOCK_DIFFERENCE,
        )
    )
    attempt = min(attempts, key=lambda a: (abs(a.requested_at - called_at), -a.id), default=None)
    if attempt is None or (
        client.allowed_process_ids and attempt.process_id not in client.allowed_process_ids
    ):
        raise RequestRefused(
            404, "We have no call for this case_id and number waiting for a result."
        )
    return attempt


def _is_in_time_after_all(db: Session, case: Case, attempt: BotCallAttempt) -> bool:
    """We stopped waiting, but nothing was done with the customer since (plan, A28)."""
    if attempt.state not in (AttemptState.ASSUMED, AttemptState.NO_RESULT):
        return False
    if case.status not in NOT_STARTED or attempt.round_no != case.round_no:
        return False
    if is_clear(attempt) and attempt.disposition == Disposition.NOT_SUCCESSFUL:
        # Exactly what was assumed: the next step is already planned.
        return False
    db.flush()
    newer_call = select(BotCallAttempt.id).where(
        BotCallAttempt.case_id == case.id,
        BotCallAttempt.round_no == case.round_no,
        BotCallAttempt.attempt_no > attempt.attempt_no,
        BotCallAttempt.state != AttemptState.NOT_PLACED,
    )
    email = select(EmailAttempt.id).where(
        EmailAttempt.case_id == case.id, EmailAttempt.round_no == case.round_no
    )
    if db.scalar(select(newer_call.exists() | email.exists())):
        return False
    if attempt.disposition == Disposition.CALLBACK:
        # Asked again on the one extra call (A24): Email CPV, which is already planned.
        process = db.get_one(Process, case.process_id, populate_existing=True)
        return calls_made(db, case) <= 1 + process.retry_count
    return True


def is_clear(attempt: BotCallAttempt) -> bool:
    """False for a word we do not know, or a contradiction such as "busy" and "verified".

    The outcome is optional until phase 2 (plan, D18).
    """
    if attempt.disposition is None or attempt.call_outcome == UNKNOWN_OUTCOME:
        return False
    if attempt.call_outcome is None or attempt.disposition == Disposition.NOT_SUCCESSFUL:
        return True
    return attempt.call_outcome == CallOutcome.CONNECTED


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
    elif attempt.disposition == Disposition.CALLBACK:
        _callback(db, case, attempt, actor)
    else:
        retry_or_email(db, case, attempt, actor)


def _callback(db: Session, case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    """Plan, section 2.11: counts as a retry, and is honoured once over the limit (D20, D21)."""
    process = db.get_one(Process, case.process_id, populate_existing=True)
    db.flush()
    made, allowed = calls_made(db, case), 1 + process.retry_count
    details = {"attempt": attempt.attempt_no}
    if made > allowed:
        # Asked again on the one extra call (A24).
        move(case, CaseStatus.EMAIL_CPV_QUEUED, actor, reason="CALLBACK_LIMIT", details=details)
        case.next_action_at = clock.now()
        return
    # The callback is retry number `made`; above the process's retries it is the extra call.
    details |= {"callback_at": attempt.callback_at.isoformat(), "retry": made, "of": allowed - 1}
    move(case, CaseStatus.CALLBACK_SCHEDULED, actor, details=details)
    case.next_action_at = attempt.callback_at


def _keep_in_history(case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    """The case went on without this result, so its status does not change."""
    case.last_activity_at = clock.now()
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
