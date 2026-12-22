"""Correcting a case in manual review and calling the customer again (plan, section 2.8)."""

from sqlalchemy.orm import Session

from app.core import clock
from app.core.encryption import fingerprint
from app.core.errors import Refused
from app.core.settings import get_settings
from app.models import Case, CaseComment, CaseEdit, CaseStatus, CpvMaster, FieldType, Process, User
from app.services.access import Access
from app.services.audit import AuditAction, Change, record
from app.services.auth import actor_of
from app.services.cases import MAX_VALUE, clean, set_values
from app.workflow.engine import lock_case
from app.workflow.status import move


def not_allowed_because(case: Case) -> str | None:
    """Why the customer cannot be called again."""
    limit = get_settings().max_reinitiations
    if case.round_no > limit:
        return f"This case was already re-initiated {limit} times, which is the limit."
    return None


def reinitiate(
    db: Session,
    user: User,
    access: Access,
    case_id: int,
    *,
    round_no: int,
    values: dict[str, str],
    comment: str,
    ip: str | None,
) -> None:
    """Saves the corrections, the comment and the new round together, or nothing.

    The caller has checked that this person may open the case.
    """
    case = lock_case(db, case_id)
    if case is None or case.status != CaseStatus.MANUAL_REVIEW or case.round_no != round_no:
        raise Refused("Someone else has already changed this case. Reload the page.")
    reason = not_allowed_because(case)
    if reason:
        raise Refused(reason)
    comment = clean(comment)
    if not comment:
        raise Refused("Write what you fixed.")

    master = db.get_one(CpvMaster, case.cpv_master_id)
    fields = {field.name: field for field in master.fields}
    edits = []
    for name, typed in values.items():
        new, old = clean(typed), case.field_values.get(name, "")
        if new == old:
            continue
        if name not in fields:
            raise Refused(f'The field "{name[:100]}" cannot be changed.')
        if fields[name].is_masked and not access.is_admin:
            raise Refused(f'Only an Admin can change "{name}", because it is masked.')
        if len(new) > MAX_VALUE:
            raise Refused(f'"{name}" is longer than {MAX_VALUE} characters.')
        edits.append(CaseEdit(field=name, old_value=old, new_value=new))

    old_mobile = case.mobile
    changed = {edit.field: edit.new_value for edit in edits}
    invalid = set_values(case, fields, case.field_values | changed)
    if case.mobile is None:
        mobile = next(f for f in fields.values() if f.field_type == FieldType.MOBILE)
        if mobile.is_masked and not access.is_admin:
            raise Refused(f'"{mobile.name}" is not a valid UAE mobile. Ask an Admin to correct it.')
        raise Refused(f'"{mobile.name}" must be a UAE mobile number, such as 050 123 4567.')
    wrong = [name for name in invalid if name in changed]
    if wrong and fields[wrong[0]].field_type == FieldType.BOOKING_DATE:
        raise Refused(f'"{wrong[0]}" must be a date written as YYYY-MM-DD, such as 2026-12-21.')
    if wrong:
        raise Refused(f'"{wrong[0]}" is not a valid email address.')
    case.mobile_fingerprint = fingerprint("mobile", case.mobile)
    if case.mobile != old_mobile:
        case.dnc_status = None

    case.round_no += 1
    process = db.get_one(Process, case.process_id)
    to = CaseStatus.DNC_CHECK if process.dnc_enabled else CaseStatus.BOT_CALL_QUEUED
    actor = actor_of(user)
    event = move(case, to, actor, reason="REINITIATED", details={"round": case.round_no})
    event.edits = edits
    event.comment = CaseComment(content=comment)
    case.next_action_at = clock.now()

    target = {"entity_type": "case", "entity_id": case.number, "process_id": case.process_id}
    if edits:
        changes = [Change(edit.field, edit.old_value, edit.new_value) for edit in edits]
        record(db, actor, AuditAction.CASE_EDITED, changes=changes, ip=ip, **target)
    record(db, actor, AuditAction.CASE_REINITIATED, ip=ip, **target)
    db.commit()
