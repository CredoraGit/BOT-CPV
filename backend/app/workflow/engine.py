"""Moves cases along. Each case has at most one next action, due at `next_action_at`.

A worker first claims a due case by moving that time a few minutes ahead. If the worker stops
halfway, the case becomes due again by itself. While another company's server is contacted, no
database transaction is open; afterwards the case is read again before anything is changed.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import NamedTuple

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.encryption import fingerprint
from app.core.settings import get_settings
from app.integrations import bot, dnc, email_cpv
from app.models import (
    OPEN_STATES,
    Api,
    AttemptState,
    BotCallAttempt,
    Case,
    CaseStatus,
    CpvMaster,
    Disposition,
    DncCheck,
    DncResult,
    EmailAttempt,
    EmailState,
    FieldType,
    Process,
    ReviewReason,
)
from app.services import email_request
from app.services.api_log import log_exchanges
from app.services.audit import SYSTEM, Actor
from app.workflow.calling_hours import next_opening
from app.workflow.status import move

log = logging.getLogger(__name__)

# Longer than any request to another server can take.
CLAIM_TIME = timedelta(minutes=5)
# Waiting times after a failed DNC check. After the last one the case becomes a tech error.
DNC_RETRIES = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=5))
BUSY_WAIT = timedelta(seconds=15)
# A callback outside calling hours must happen close to the time the customer asked for (A23).
CALLBACK_WINDOW = timedelta(minutes=30)
WAITING_FOR_SETTINGS = (CaseStatus.DNC_CHECK, CaseStatus.BOT_CALL_QUEUED)


class Claim(NamedTuple):
    case_id: int
    until: datetime


def claim(db: Session) -> Claim | None:
    """Reserves the case that has been due longest. None if nothing is due."""
    now = clock.now()
    case = db.scalar(
        select(Case)
        .where(Case.next_action_at <= now)
        .order_by(Case.next_action_at, Case.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if case is None:
        db.rollback()
        return None
    claimed = Claim(case.id, now + CLAIM_TIME)
    case.next_action_at = claimed.until
    db.commit()
    return claimed


def run(db: Session, claimed: Claim) -> None:
    """Does the next action of a claimed case."""
    case = lock_case(db, claimed.case_id)
    if case is None or case.next_action_at != claimed.until:
        # Something happened since, such as a call result. The case has a new time, or none.
        return
    actions = {
        CaseStatus.RECEIVED: _start,
        CaseStatus.DNC_CHECK: _check_dnc,
        CaseStatus.BOT_CALL_QUEUED: _call,
        CaseStatus.BOT_CALL_IN_PROGRESS: _no_result,
        CaseStatus.CPV_CALL_FAILED: _retry,
        CaseStatus.CALLBACK_SCHEDULED: _callback_due,
        CaseStatus.EMAIL_CPV_QUEUED: _send_email,
    }
    action = actions.get(CaseStatus(case.status))
    if action is None:
        # Nothing happens by itself.
        case.next_action_at = None
    else:
        action(db, case)
    db.commit()


def wake(db: Session, process_id: int | None = None) -> None:
    """Looks again at cases that wait for settings or opening time. The caller commits."""
    # An email without a set time waits for settings. One with a time may be being sent right now.
    waiting = Case.status.in_([*WAITING_FOR_SETTINGS, CaseStatus.EMAIL_CPV_QUEUED])
    query = update(Case).where(waiting & Case.next_action_at.is_(None))
    if process_id is not None:
        # New calling hours also count for cases that wait for opening time.
        query = update(Case).where(
            Case.process_id == process_id,
            Case.status.in_(WAITING_FOR_SETTINGS) | (waiting & Case.next_action_at.is_(None)),
        )
    db.execute(query.values(next_action_at=clock.now()), execution_options=_NO_SYNC)


_NO_SYNC = {"synchronize_session": False}


def lock_case(db: Session, case_id: int) -> Case | None:
    return db.scalar(
        select(Case)
        .where(Case.id == case_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _queue(case: Case, to: CaseStatus, details: dict | None = None) -> None:
    move(case, to, SYSTEM, details=details)
    case.next_action_at = clock.now()


def tech_error(case: Case, reason: str, actor: Actor = SYSTEM) -> None:
    move(case, CaseStatus.TECH_ERROR, actor, reason=reason)
    case.next_action_at = None


# --- Start and DNC ---------------------------------------------------------------------------


def _start(db: Session, case: Case) -> None:
    process = db.get_one(Process, case.process_id)
    case.mobile_fingerprint = fingerprint("mobile", case.mobile)
    _queue(case, CaseStatus.DNC_CHECK if process.dnc_enabled else CaseStatus.BOT_CALL_QUEUED)


def _check_dnc(db: Session, case: Case) -> None:
    if not db.get_one(Process, case.process_id).dnc_enabled:
        _queue(case, CaseStatus.BOT_CALL_QUEUED)
        return
    result = _recent_dnc(db, case) or _ask_dnc(db, case)
    if result is not None:
        _use_dnc(case, result)


def _use_dnc(case: Case, result: DncResult) -> None:
    case.dnc_status = result
    details = {"dnc": str(result)}
    if result is DncResult.LISTED:
        _queue(case, CaseStatus.EMAIL_CPV_QUEUED, details)
    elif case.status == CaseStatus.DNC_CHECK:
        _queue(case, CaseStatus.BOT_CALL_QUEUED, details)


def _recent_dnc(db: Session, case: Case) -> DncResult | None:
    """The last clear answer for exactly this number, if it is new enough to be used."""
    oldest = clock.now() - timedelta(minutes=get_settings().dnc_fresh_minutes)
    result = db.scalar(
        select(DncCheck.result)
        .where(DncCheck.mobile_fingerprint == case.mobile_fingerprint, DncCheck.checked_at > oldest)
        .order_by(DncCheck.checked_at.desc(), DncCheck.id.desc())
        .limit(1)
    )
    return DncResult(result) if result else None


def _ask_dnc(db: Session, case: Case) -> DncResult | None:
    """None if there is no clear answer; the case then already has its next step."""
    if not get_settings().dnc_ready:
        log.warning("DNC settings are missing in .env: cases are waiting")
        case.next_action_at = None
        return None
    status, mobile, number = case.status, case.mobile, case.mobile_fingerprint
    db.commit()
    # Before the question is asked, so the answer is never thought to be newer than it is.
    asked_at = clock.now()
    answer = dnc.check(mobile)

    lock_case(db, case.id)
    log_exchanges(db, case, answer.exchanges, [mobile])
    if answer.result is not None:
        db.add(
            DncCheck(
                case_id=case.id,
                mobile_fingerprint=number,
                result=answer.result,
                checked_at=asked_at,
            )
        )
        db.flush()
    if (case.status, case.mobile_fingerprint) != (status, number):
        # Someone changed the case in the meantime.
        return None
    if answer.result is not None:
        case.tries = 0
        return answer.result
    if case.tries < len(DNC_RETRIES):
        case.next_action_at = clock.now() + DNC_RETRIES[case.tries]
        case.tries += 1
    else:
        tech_error(case, answer.problem)
    return None


# --- Bot call --------------------------------------------------------------------------------


def missing_settings(process: Process, master: CpvMaster) -> str | None:
    """Why no calls can be placed for this CPV Master. Also shown on screen."""
    if not get_settings().bot_ready:
        return "The calling system is not set up on the server (.env)"
    if process.dnc_enabled and not get_settings().dnc_ready:
        return "The DNC check is not set up on the server (.env)"
    if not process.is_active or not master.is_active:
        return "Not active"
    if not process.calling_days:
        return "Calling days are not set"
    if process.bot_process_id is None:
        return "Bot process ID is missing"
    if master.bot_campaign_id is None:
        return "Bot campaign ID is missing"
    if not master.bot_file_name:
        return "Bot file name is missing"
    return None


def _call(db: Session, case: Case) -> None:
    """Checks every rule of the plan (section 2.1) and places the call at once."""
    settings = get_settings()
    # One worker at a time per process, so two cannot both take the last free slot.
    db.execute(select(func.pg_advisory_xact_lock(1, case.process_id)))
    now = clock.now()
    process = db.get_one(Process, case.process_id, populate_existing=True)
    master = db.get_one(CpvMaster, case.cpv_master_id, populate_existing=True)
    if missing_settings(process, master):
        case.next_action_at = None
        return
    callback = callback_asked(db, case)
    if callback is not None and now < callback.callback_at:
        # Never earlier than the customer asked, also after an Admin restarted the case.
        case.next_action_at = callback.callback_at
        return
    opening = next_opening(process, now)
    # The customer's request counts as consent to a call outside calling hours (plan, D19).
    customer_time = callback is not None and now <= callback.callback_at + CALLBACK_WINDOW
    if opening != now and not customer_time:
        case.next_action_at = opening
        return

    if calls_made(db, case) >= call_limit(db, case, process):
        _queue(case, CaseStatus.EMAIL_CPV_QUEUED)
        return
    if _number_is_busy(db, case):
        case.next_action_at = now + BUSY_WAIT
        return
    open_calls = db.scalar(
        select(func.count())
        .select_from(BotCallAttempt)
        .where(BotCallAttempt.process_id == process.id, BotCallAttempt.state.in_(OPEN_STATES))
    )
    if open_calls >= settings.max_calls_per_process:
        _wait_for_free_slot(db, case)
        return
    if process.dnc_enabled:
        result = _recent_dnc(db, case)
        if result is None:
            # Contacting DNC takes time, so afterwards all rules are checked again.
            result = _ask_dnc(db, case)
            if result is not None:
                _use_dnc(case, result)
                case.next_action_at = clock.now()
            return
        _use_dnc(case, result)
        if case.status != CaseStatus.BOT_CALL_QUEUED:
            return
    extra = {"callback": True, "outside_hours": opening != now} if callback else {}
    _place_call(db, case, process, master, extra)


def _attempts(case: Case) -> Select:
    """Of the current round."""
    return (
        select(func.count())
        .select_from(BotCallAttempt)
        .where(BotCallAttempt.case_id == case.id, BotCallAttempt.round_no == case.round_no)
    )


def calls_made(db: Session, case: Case) -> int:
    """Calls that count towards the limit: all except those that certainly did not happen."""
    return db.scalar(_attempts(case).where(BotCallAttempt.state != AttemptState.NOT_PLACED))


def callback_asked(db: Session, case: Case) -> BotCallAttempt | None:
    """The last call of this round, if on it the customer asked to be called again."""
    last = db.scalar(
        select(BotCallAttempt)
        .where(
            BotCallAttempt.case_id == case.id,
            BotCallAttempt.round_no == case.round_no,
            BotCallAttempt.state != AttemptState.NOT_PLACED,
        )
        .order_by(BotCallAttempt.attempt_no.desc())
        .limit(1)
    )
    asked = last is not None and last.disposition == Disposition.CALLBACK and last.callback_at
    return last if asked else None


def call_limit(db: Session, case: Case, process: Process) -> int:
    """Calls allowed in this round. A callback asked on the last call is still made (plan, D21)."""
    return 1 + process.retry_count + (1 if callback_asked(db, case) else 0)


def _retry(db: Session, case: Case) -> None:
    """The retry gap is over. Hours, limit and DNC are checked again before the call."""
    _queue(case, CaseStatus.BOT_CALL_QUEUED)


def _callback_due(db: Session, case: Case) -> None:
    """The time the customer asked for. Every rule but hours and limit is checked again."""
    _queue(case, CaseStatus.BOT_CALL_QUEUED, {"callback": True})


def _number_is_busy(db: Session, case: Case) -> bool:
    """A call to this number, for any case, is open or may still be going on."""
    recently = clock.now() - timedelta(minutes=get_settings().bot_result_minutes)
    return db.scalar(
        select(
            select(BotCallAttempt)
            .where(
                BotCallAttempt.mobile_fingerprint == case.mobile_fingerprint,
                BotCallAttempt.state.in_(OPEN_STATES)
                | (
                    (BotCallAttempt.state == AttemptState.UNCERTAIN)
                    & BotCallAttempt.result_at.is_(None)
                    & (BotCallAttempt.requested_at > recently)
                ),
            )
            .exists()
        )
    )


def _wait_for_free_slot(db: Session, case: Case) -> None:
    """Lets all due cases of the process wait, so thousands do not ask one by one."""
    now = clock.now()
    case.next_action_at = now + BUSY_WAIT
    db.execute(
        update(Case)
        .where(
            Case.process_id == case.process_id,
            Case.status == CaseStatus.BOT_CALL_QUEUED,
            Case.next_action_at <= now,
        )
        .values(next_action_at=now + BUSY_WAIT),
        execution_options=_NO_SYNC,
    )


def _place_call(db: Session, case: Case, process: Process, master: CpvMaster, extra: dict) -> None:
    def value(field_name: str | None) -> str:
        return case.field_values.get(field_name, "") if field_name else ""

    name_field = next(f.name for f in master.fields if f.field_type == FieldType.CUSTOMER_NAME)
    request = bot.CallRequest(
        case_id=case.number,
        mobile=case.mobile,
        customer_name=value(name_field),
        card_name=value(master.bot_card_name_field),
        sales_agent_name=value(master.bot_sales_agent_field),
        agent_code=value(master.bot_agent_code_field),
        process_id=process.bot_process_id,
        campaign_id=master.bot_campaign_id,
        file_name=master.bot_file_name,
    )
    attempt_no = db.scalar(_attempts(case)) + 1
    attempt = BotCallAttempt(
        case_id=case.id,
        process_id=process.id,
        round_no=case.round_no,
        attempt_no=attempt_no,
        mobile_fingerprint=case.mobile_fingerprint,
        state=AttemptState.REQUESTING,
        requested_at=clock.now(),
        customer_requested=bool(extra),
    )
    try:
        with db.begin_nested():
            db.add(attempt)
    except IntegrityError:
        # Another process has just started a call to this number.
        case.next_action_at = clock.now() + BUSY_WAIT
        return
    details = {"attempt": attempt_no, **extra}
    move(case, CaseStatus.BOT_CALL_IN_PROGRESS, SYSTEM, details=details)
    case.next_action_at = clock.now() + CLAIM_TIME
    # Saved before the request is sent: whatever happens now, this call is never repeated.
    db.commit()

    answer = bot.start_call(request)

    lock_case(db, case.id)
    customer = [request.customer_name, request.card_name, request.sales_agent_name]
    log_exchanges(db, case, [answer.exchange], [case.mobile, *customer, request.agent_code])
    db.refresh(attempt, with_for_update=True)
    if attempt.state != AttemptState.REQUESTING:
        # The result was faster than the answer to our request.
        return
    attempt.state = answer.state
    attempt.vendor_record_id = answer.record_id
    if answer.state is AttemptState.WAITING:
        settings = get_settings()
        minutes = settings.bot_no_answer_minutes or settings.bot_result_minutes
        case.next_action_at = attempt.requested_at + timedelta(minutes=minutes)
    else:
        tech_error(case, answer.problem)


def _no_result(db: Session, case: Case) -> None:
    """The result did not come in time, or the worker stopped while the request was sent."""
    attempt = db.scalar(
        select(BotCallAttempt)
        .where(BotCallAttempt.case_id == case.id, BotCallAttempt.state.in_(OPEN_STATES))
        .with_for_update()
    )
    if attempt is None or attempt.state == AttemptState.REQUESTING:
        if attempt is not None:
            attempt.state = AttemptState.UNCERTAIN
        tech_error(case, "BOT_UNCERTAIN")
    elif get_settings().bot_no_answer_minutes and not _results_are_missing(db, case):
        # The vendor only sees answered calls, so nobody answered this one (plan, D32).
        attempt.state = AttemptState.ASSUMED
        retry_or_email(db, case, attempt, SYSTEM)
    else:
        attempt.state = AttemptState.NO_RESULT
        tech_error(case, "BOT_NO_RESULT")


def _results_are_missing(db: Session, case: Case) -> bool:
    """So many calls in a row without a result that the results do not reach us (plan, A29).

    Without this, an outage at the vendor would mean calling and emailing everybody again.
    """
    limit = get_settings().bot_no_answer_limit
    ended = (AttemptState.ASSUMED, AttemptState.NO_RESULT, AttemptState.DONE)
    latest = db.scalars(
        select(BotCallAttempt.result_at)
        .where(BotCallAttempt.process_id == case.process_id, BotCallAttempt.state.in_(ended))
        .order_by(BotCallAttempt.requested_at.desc(), BotCallAttempt.id.desc())
        .limit(limit)
    ).all()
    return len(latest) == limit and not any(latest)


def retry_or_email(db: Session, case: Case, attempt: BotCallAttempt, actor: Actor) -> None:
    """The call did not succeed: call again after the gap, or Email CPV after the last call."""
    process = db.get_one(Process, case.process_id, populate_existing=True)
    db.flush()
    retry = calls_made(db, case) < call_limit(db, case, process)
    to = CaseStatus.CPV_CALL_FAILED if retry else CaseStatus.EMAIL_CPV_QUEUED
    details = {"attempt": attempt.attempt_no}
    move(case, to, actor, reason=attempt.call_outcome, details=details)
    case.next_action_at = clock.now()
    if retry:
        due = clock.now() + timedelta(minutes=process.retry_gap_minutes)
        case.next_action_at = next_opening(process, due) or due


# --- Email CPV -------------------------------------------------------------------------------


def missing_email_settings(process: Process, master: CpvMaster) -> str | None:
    """Why no emails can be sent for this CPV Master. Also shown on screen."""
    if not process.is_active or not master.is_active:
        return "Not active"
    if process.email_api is None:
        return "The process has no Email CPV API"
    try:
        template = email_request.parse(process.email_api.raw_request)
        template.check_environment()
    except email_request.RequestProblem as problem:
        return str(problem)
    missing = sorted(template.fields - {field.name for field in master.fields})
    return f'The field "{missing[0]}" does not exist' if missing else None


def _send_email(db: Session, case: Case) -> None:
    """Sends one email per round (plan, D8), at any hour. The customer's answer is phase 2 (D15)."""
    attempt = db.scalar(
        select(EmailAttempt).where(
            EmailAttempt.case_id == case.id,
            EmailAttempt.round_no == case.round_no,
            EmailAttempt.state == EmailState.SENDING,
        )
    )
    if attempt is not None:
        # The worker stopped while sending. The email may have been sent, so it is not repeated.
        attempt.state = EmailState.UNCERTAIN
        tech_error(case, "EMAIL_UNCERTAIN")
        return
    if case.email is None:
        move(case, CaseStatus.MANUAL_REVIEW, SYSTEM, reason=ReviewReason.NO_EMAIL)
        case.next_action_at = None
        return
    process = db.get_one(Process, case.process_id, populate_existing=True)
    master = db.get_one(CpvMaster, case.cpv_master_id, populate_existing=True)
    if missing_email_settings(process, master):
        case.next_action_at = None
        return

    template = email_request.parse(process.email_api.raw_request)
    attempt = EmailAttempt(
        id=uuid.uuid4(),
        case_id=case.id,
        round_no=case.round_no,
        email=case.email,
        state=EmailState.SENDING,
        requested_at=clock.now(),
    )
    values = {
        # The checked address, not the text as typed in the form.
        field.name: case.email
        if field.field_type == FieldType.EMAIL
        else case.field_values.get(field.name, "")
        for field in master.fields
    }
    request = template.fill(values | {"case_id": case.number, "attempt_id": str(attempt.id)})
    db.add(attempt)
    # Saved before the request is sent: whatever happens now, this email is never repeated.
    db.commit()

    shown = {"fields": sorted(template.fields), "attempt_id": str(attempt.id)}
    exchange = email_cpv.send_request(Api.EMAIL_CPV, request, template.address, shown)

    lock_case(db, case.id)
    log_exchanges(db, case, [exchange], values.values())
    db.refresh(attempt, with_for_update=True)
    if attempt.state != EmailState.SENDING:
        # It took so long that another worker already marked it as uncertain.
        return
    status = exchange.status
    if status is not None and 200 <= status < 300:
        attempt.state = EmailState.SENT
        move(case, CaseStatus.EMAIL_CPV_SENT, SYSTEM)
        case.next_action_at = None
    elif not exchange.reached:
        attempt.state = EmailState.NOT_SENT
        tech_error(case, "EMAIL_NOT_REACHED")
    elif status is not None and 400 <= status < 500:
        attempt.state = EmailState.NOT_SENT
        tech_error(case, "EMAIL_REFUSED")
    else:
        # No answer or a server error: the email may have been sent.
        attempt.state = EmailState.UNCERTAIN
        tech_error(case, "EMAIL_UNCERTAIN")
