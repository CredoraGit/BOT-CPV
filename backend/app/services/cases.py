"""Receiving cases from Power Automate (plan, section 2.6)."""

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.contact import normalise_email, normalise_mobile
from app.core.errors import RequestRefused
from app.core.masking import mask
from app.models import (
    ApiClient,
    Case,
    CaseStatus,
    CpvMaster,
    CpvMasterField,
    FieldType,
    Process,
    ReviewReason,
)
from app.services import booking
from app.services.api_clients import actor_of
from app.services.audit import SYSTEM, AuditAction, record
from app.services.case_search import tokens_for
from app.workflow.status import FINISHED, move

ROUTING = ("process", "cpv_master", "submission_id")
# Microsoft Forms allows answers of up to 4,000 characters.
MAX_VALUE = 4000


@dataclass
class Received:
    case: Case
    created: bool
    missing: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)


def parse_body(body: bytes) -> dict[str, str]:
    """Reads the JSON. Every value becomes text, exactly as it was written."""

    def unique_names(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        names = [name for name, _ in pairs]
        if len(set(names)) != len(names):
            raise RequestRefused(422, "The same name appears twice in the JSON.")
        return dict(pairs)

    try:
        # Numbers stay text, so 0501234567 or 1.50 is never changed by rounding.
        data = json.loads(body, parse_int=str, parse_float=str, object_pairs_hook=unique_names)
    except (ValueError, RecursionError):
        raise RequestRefused(400, "The body is not valid JSON.") from None
    if not isinstance(data, dict):
        raise RequestRefused(422, "The body must be one JSON object: { ... }.")
    return {clean(name): _as_text(clean(name), value) for name, value in data.items()}


def clean(text: str) -> str:
    """Removes characters that cannot be stored or shown."""
    text = text.encode("utf-8", "replace").decode()
    return "".join(char for char in text if char.isprintable() or char in "\n\t").strip()


def _as_text(name: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if not isinstance(value, str):
        raise RequestRefused(422, f'"{name[:100]}" must be a text, not a list or object.')
    value = clean(value)
    if len(value) > MAX_VALUE:
        raise RequestRefused(422, f'"{name[:100]}" is longer than {MAX_VALUE} characters.')
    return value


def masked_for_log(data: dict[str, str]) -> str:
    """The request as kept in the call log."""
    shown = {
        name[:100]: value[:100] if name in ROUTING else mask(value[:MAX_VALUE])
        for name, value in data.items()
    }
    return json.dumps(shown, ensure_ascii=False)


def _find_master(db: Session, client: ApiClient, data: dict[str, str]) -> CpvMaster:
    for name in ROUTING:
        if not data.get(name):
            raise RequestRefused(422, f'"{name}" is missing.')
    if len(data["submission_id"]) > 100:
        raise RequestRefused(422, '"submission_id" is longer than 100 characters.')
    # Locked against changes of the CPV Master's fields while this case is being saved.
    # Other cases do not have to wait.
    process = db.scalar(
        select(Process)
        .where(Process.name == data["process"], Process.is_active)
        .with_for_update(read=True)
    )
    if process is None:
        raise RequestRefused(422, f'There is no process named "{data["process"][:100]}".')
    if client.allowed_process_ids and process.id not in client.allowed_process_ids:
        raise RequestRefused(403, "This key may not send cases for this process.")
    master = db.scalar(
        select(CpvMaster).where(
            CpvMaster.process_id == process.id,
            CpvMaster.name == data["cpv_master"],
            CpvMaster.is_active,
        )
    )
    if master is None:
        raise RequestRefused(
            422, f'{process.name} has no CPV Master named "{data["cpv_master"][:100]}".'
        )
    return master


def _existing(db: Session, master: CpvMaster, submission_id: str) -> Case | None:
    return db.scalar(
        select(Case).where(Case.cpv_master_id == master.id, Case.submission_id == submission_id)
    )


def receive(db: Session, client: ApiClient, data: dict[str, str], ip: str | None) -> Received:
    """Saves one case. The caller commits."""
    master = _find_master(db, client, data)
    existing = _existing(db, master, data["submission_id"])
    if existing is not None:
        return Received(existing, created=False)

    fields = {f.name: f for f in master.fields}
    unknown = [name for name in data if name not in fields and name not in ROUTING]
    if unknown:
        raise RequestRefused(
            422,
            f'The CPV Master "{master.name}" has no field named "{unknown[0][:100]}". '
            "Names must be exactly the same.",
        )
    values = {name: data.get(name, "") for name in fields}
    result = _new_case(master, fields, values, data["submission_id"])
    case = result.case
    actor = actor_of(client)
    details = {"missing_fields": result.missing, "invalid_fields": result.invalid}
    move(case, CaseStatus.RECEIVED, actor, details={k: v for k, v in details.items() if v} or None)
    if case.mobile is None:
        move(case, CaseStatus.MANUAL_REVIEW, SYSTEM, reason=ReviewReason.INVALID_DATA)
    else:
        case.next_action_at = case.inserted_at
    try:
        with db.begin_nested():
            db.add(case)
    except IntegrityError:
        # The same submission arrived twice at the same moment.
        existing = _existing(db, master, data["submission_id"])
        if existing is None:
            raise
        return Received(existing, created=False)
    record(
        db,
        actor,
        AuditAction.CASE_RECEIVED,
        entity_type="case",
        entity_id=case.number,
        process_id=case.process_id,
        ip=ip,
    )
    return result


def set_values(case: Case, fields: dict[str, CpvMasterField], values: dict[str, str]) -> list[str]:
    """Saves the values, ready for calls, emails and search. Returns the names of invalid ones."""

    def contact(type_: FieldType, normalise) -> str | None:
        name = next((name for name, f in fields.items() if f.field_type == type_), None)
        if name is None or not values.get(name):
            return None
        value = normalise(values[name])
        if value is None:
            invalid.append(name)
        return value

    invalid: list[str] = []
    case.field_values = values
    case.search_tokens = tokens_for(values)
    case.mobile = contact(FieldType.MOBILE, normalise_mobile)
    case.email = contact(FieldType.EMAIL, normalise_email)
    # Not valid: kept as received, with no aging. The case is still called (D25).
    case.booking_date = contact(FieldType.BOOKING_DATE, booking.parse)
    return invalid


def _new_case(
    master: CpvMaster, fields: dict[str, CpvMasterField], values: dict[str, str], submission: str
) -> Received:
    case = Case(
        process_id=master.process_id,
        cpv_master_id=master.id,
        submission_id=submission,
        inserted_at=clock.now(),
    )
    invalid = set_values(case, fields, values)
    missing = [name for name, value in values.items() if not value]
    return Received(case, True, missing, invalid)


VERIFIED = (CaseStatus.CPV_SUCCESS, CaseStatus.EMAIL_CPV_SUCCESS)


@dataclass(frozen=True)
class MasterCounts:
    """Of the cases received in the chosen days (plan v2.6, D29 to D31)."""

    total: int = 0
    verified: int = 0
    # Not finished yet, also manual review and tech errors.
    pending: int = 0
    # Received today, whatever the days chosen.
    today: int = 0


def counts_by_master(
    db: Session, start: date | None = None, end: date | None = None
) -> dict[int, MasterCounts]:
    """Only status and time are read; no customer data. Days are Dubai days, both included."""
    received = []
    if start is not None:
        received.append(Case.inserted_at >= clock.midnight(start))
    if end is not None:
        received.append(Case.inserted_at < clock.midnight(end + timedelta(days=1)))
    chosen = and_(true(), *received)
    rows = db.execute(
        select(
            Case.cpv_master_id,
            func.count().filter(chosen),
            func.count().filter(chosen, Case.status.in_(VERIFIED)),
            func.count().filter(chosen, Case.status.not_in(list(FINISHED))),
            func.count().filter(Case.inserted_at >= clock.start_of_today()),
        ).group_by(Case.cpv_master_id)
    )
    return {master_id: MasterCounts(*counts) for master_id, *counts in rows}
