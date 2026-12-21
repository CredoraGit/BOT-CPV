"""Tech errors: what they mean, and restarting the cases (plan, sections 1.3 and 2.3, D10)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.encryption import fingerprint
from app.core.errors import Refused
from app.models import (
    OPEN_STATES,
    AttemptState,
    BotCallAttempt,
    Case,
    CaseEvent,
    CaseStatus,
    CpvMaster,
    EmailAttempt,
    EmailState,
    Process,
    User,
)
from app.services.audit import Actor, AuditAction, record
from app.services.auth import actor_of
from app.workflow.engine import call_limit, calls_made, tech_error
from app.workflow.results import apply_result, is_clear
from app.workflow.status import move

BATCH = 200
SHOWN = 100


class FailedApi(StrEnum):
    """First word of every failure reason."""

    DNC = "DNC"
    BOT = "BOT"
    EMAIL = "EMAIL"


API_NAMES = {FailedApi.DNC: "DNC check", FailedApi.BOT: "Bot call", FailedApi.EMAIL: "Email CPV"}

REASONS = {
    "DNC_TOKEN_REFUSED": "The DNC service refused our sign-in",
    "DNC_NO_ANSWER": "The DNC service did not answer",
    "DNC_ERROR": "The DNC service answered with an error",
    "DNC_UNCLEAR": "The DNC service gave an unclear answer",
    "BOT_NOT_REACHED": "The calling system could not be reached",
    "BOT_REFUSED": "The calling system refused the call",
    "BOT_UNCERTAIN": "No clear answer from the calling system",
    "BOT_NO_RESULT": "The call result did not arrive in time",
    "BOT_UNKNOWN_RESULT": "The call result was not understood",
    "EMAIL_NOT_REACHED": "The email service could not be reached",
    "EMAIL_REFUSED": "The email service refused the email",
    "EMAIL_UNCERTAIN": "No clear answer from the email service",
    "DNC_RESTORED": "Stopped because a backup was restored",
    "BOT_RESTORED": "Stopped because a backup was restored",
    "EMAIL_RESTORED": "Stopped because a backup was restored",
}
# The customer may already have been called or emailed.
MAYBE_CONTACTED = (
    "BOT_UNCERTAIN",
    "BOT_NO_RESULT",
    "BOT_UNKNOWN_RESULT",
    "EMAIL_UNCERTAIN",
    "DNC_RESTORED",
    "BOT_RESTORED",
    "EMAIL_RESTORED",
)
# The step at which a case continues after a backup was restored.
AFTER_RESTORE = {
    CaseStatus.RECEIVED: "DNC_RESTORED",
    CaseStatus.DNC_CHECK: "DNC_RESTORED",
    CaseStatus.BOT_CALL_QUEUED: "BOT_RESTORED",
    CaseStatus.CPV_CALL_FAILED: "BOT_RESTORED",
    CaseStatus.CALLBACK_SCHEDULED: "BOT_RESTORED",
    # Its result may have arrived after the backup was made.
    CaseStatus.BOT_CALL_IN_PROGRESS: "BOT_NO_RESULT",
    CaseStatus.EMAIL_CPV_QUEUED: "EMAIL_RESTORED",
}


def failed_at(api: FailedApi) -> ColumnElement[bool]:
    return Case.failure_reason.startswith(f"{api}_", autoescape=True)


# --- For the screen --------------------------------------------------------------------------


@dataclass(frozen=True)
class Group:
    process_id: int
    process_name: str
    api: FailedApi
    count: int
    maybe_contacted: int


@dataclass(frozen=True)
class FailedCase:
    id: int
    number: str
    process_name: str
    master_id: int
    master_name: str
    reason: str
    failed_since: datetime
    maybe_contacted: bool
    result_arrived_late: bool


def count(db: Session) -> int:
    query = select(func.count()).select_from(Case).where(Case.status == CaseStatus.TECH_ERROR)
    return db.scalar(query)


def groups(db: Session) -> list[Group]:
    api = func.split_part(Case.failure_reason, "_", 1)
    contacted = func.count().filter(Case.failure_reason.in_(MAYBE_CONTACTED))
    rows = db.execute(
        select(Process.id, Process.name, api, func.count(), contacted)
        .join(Case, Case.process_id == Process.id)
        .where(Case.status == CaseStatus.TECH_ERROR)
        .group_by(Process.id, Process.name, api)
        .order_by(Process.name, api)
    )
    return [Group(id_, name, FailedApi(a), total, maybe) for id_, name, a, total, maybe in rows]


def newest_cases(db: Session) -> list[FailedCase]:
    since = (
        select(func.max(CaseEvent.occurred_at))
        .where(CaseEvent.case_id == Case.id, CaseEvent.to_status == CaseStatus.TECH_ERROR)
        .where(CaseEvent.from_status != CaseStatus.TECH_ERROR)
        .scalar_subquery()
    )
    rows = db.execute(
        select(Case, Process.name, CpvMaster.name, since)
        .join(Process, Process.id == Case.process_id)
        .join(CpvMaster, CpvMaster.id == Case.cpv_master_id)
        .where(Case.status == CaseStatus.TECH_ERROR)
        .order_by(since.desc(), Case.id.desc())
        .limit(SHOWN)
    )
    return [
        FailedCase(
            id=case.id,
            number=case.number,
            process_name=process,
            master_id=case.cpv_master_id,
            master_name=master,
            reason=REASONS.get(case.failure_reason, case.failure_reason),
            failed_since=failed_since,
            maybe_contacted=maybe_contacted(db, case),
            result_arrived_late=late_result(db, case) is not None,
        )
        for case, process, master, failed_since in rows
    ]


# --- Restarting ------------------------------------------------------------------------------


def restart_case(db: Session, admin: User, case_id: int, ip: str | None) -> Case:
    if not _restart(db, admin, [case_id], Case.status == CaseStatus.TECH_ERROR, ip):
        raise Refused("This case is no longer a tech error. Reload the page.")
    db.commit()
    return db.get_one(Case, case_id)


def restart_all(db: Session, admin: User, process_id: int, api: FailedApi, ip: str | None) -> int:
    """Returns how many cases were restarted."""
    still_failed = (
        (Case.status == CaseStatus.TECH_ERROR) & (Case.process_id == process_id) & failed_at(api)
    )
    # Chosen once, so a case that fails again right away is not restarted over and over.
    ids = list(db.scalars(select(Case.id).where(still_failed).order_by(Case.id)))
    restarted = 0
    for start in range(0, len(ids), BATCH):
        restarted += _restart(db, admin, ids[start : start + BATCH], still_failed, ip)
        # In parts, so the workers can continue in between.
        db.commit()
    return restarted


def _restart(
    db: Session, admin: User, ids: Sequence[int], still_failed: ColumnElement[bool], ip: str | None
) -> int:
    cases = db.scalars(
        select(Case)
        .where(Case.id.in_(ids), still_failed)
        .options(selectinload(Case.events))
        .order_by(Case.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for case in cases:
        _restart_one(db, case, actor_of(admin))
        record(
            db,
            actor_of(admin),
            AuditAction.CASE_REINITIATED,
            entity_type="case",
            entity_id=case.number,
            process_id=case.process_id,
            ip=ip,
        )
    return len(cases)


def _restart_one(db: Session, case: Case, actor: Actor) -> None:
    attempt = late_result(db, case)
    if attempt is not None:
        # The result came after all, so the customer does not have to be called again.
        apply_result(db, case, attempt, actor)
        return
    move(case, _next_step(db, case), actor, reason="REINITIATED")
    case.next_action_at = clock.now()


def _next_step(db: Session, case: Case) -> CaseStatus:
    api = case.failure_reason.partition("_")[0]
    if api == FailedApi.DNC:
        return CaseStatus.DNC_CHECK
    process = db.get_one(Process, case.process_id)
    if api == FailedApi.BOT and calls_made(db, case) < call_limit(db, case, process):
        return CaseStatus.BOT_CALL_QUEUED
    return CaseStatus.EMAIL_CPV_QUEUED


def maybe_contacted(db: Session, case: Case) -> bool:
    """Restarting could contact the customer a second time."""
    return case.failure_reason in MAYBE_CONTACTED and late_result(db, case) is None


def late_result(db: Session, case: Case) -> BotCallAttempt | None:
    if case.failure_reason not in ("BOT_UNCERTAIN", "BOT_NO_RESULT"):
        return None
    attempt = db.scalar(
        select(BotCallAttempt)
        .where(BotCallAttempt.case_id == case.id, BotCallAttempt.round_no == case.round_no)
        .order_by(BotCallAttempt.attempt_no.desc())
        .limit(1)
    )
    late = attempt and attempt.state in (AttemptState.UNCERTAIN, AttemptState.NO_RESULT)
    return attempt if late and attempt.result_at and is_clear(attempt) else None


# --- After a backup was restored -------------------------------------------------------------


def stop_after_restore(db: Session, actor: Actor) -> int:
    """Stops every case that would continue by itself. The caller commits.

    A backup is hours old. Customers who were called or emailed after it was made would otherwise
    be contacted again. An Admin decides when these cases continue.
    """
    db.execute(
        update(BotCallAttempt)
        .where(BotCallAttempt.state.in_(OPEN_STATES))
        .values(state=AttemptState.NO_RESULT)
    )
    db.execute(
        update(EmailAttempt)
        .where(EmailAttempt.state == EmailState.SENDING)
        .values(state=EmailState.UNCERTAIN)
    )
    stopped = 0
    moving = select(Case).where(Case.status.in_(AFTER_RESTORE)).order_by(Case.id).limit(BATCH)
    while cases := db.scalars(moving.options(selectinload(Case.events))).all():
        for case in cases:
            if case.mobile_fingerprint is None:
                # Normally set at the first step, which is skipped now.
                case.mobile_fingerprint = fingerprint("mobile", case.mobile)
            tech_error(case, AFTER_RESTORE[CaseStatus(case.status)], actor)
        db.flush()
        stopped += len(cases)
    return stopped
