"""Processes, their Email CPV API, and CPV Masters. Every change is written to the audit log."""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core import clock
from app.core.errors import Refused
from app.core.settings import get_settings
from app.models import Api, ApiCall, CpvMaster, CpvMasterField, EmailApi, FieldType, Process, User
from app.services import email_request
from app.services.audit import AuditAction, Change, record
from app.services.auth import actor_of
from app.workflow.engine import wake

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MAX_FIELDS = 100
# Names the system uses itself: in the incoming case request and as placeholders.
RESERVED_NAMES = {"process", "cpv_master", "submission_id", "case_id", "attempt_id"}
TYPE_LABELS = {
    FieldType.TEXT: "Text",
    FieldType.MOBILE: "Mobile",
    FieldType.EMAIL: "Email",
    FieldType.CUSTOMER_NAME: "Customer name",
    FieldType.REFERENCE: "Reference",
}


class ConfigError(Refused):
    """The configuration is not valid."""


@dataclass(frozen=True)
class EmailApiData:
    name: str
    description: str
    raw_request: str


@dataclass(frozen=True)
class ProcessData:
    name: str
    description: str
    dnc_enabled: bool
    retry_count: int
    retry_gap_minutes: int
    calling_days: Sequence[int]
    calling_from: time
    calling_to: time
    bot_process_id: int | None = None
    email_api: EmailApiData | None = None


@dataclass(frozen=True)
class FieldData:
    name: str
    type: FieldType
    masked: bool


@dataclass(frozen=True)
class MasterData:
    process_id: int
    name: str
    description: str
    fields: Sequence[FieldData]
    bot_campaign_id: int | None = None
    bot_file_name: str | None = None
    bot_card_name_field: str | None = None
    bot_sales_agent_field: str | None = None
    bot_agent_code_field: str | None = None


def list_processes(db: Session) -> list[Process]:
    query = (
        select(Process)
        .options(joinedload(Process.email_api), selectinload(Process.masters))
        .order_by(Process.name)
    )
    return list(db.scalars(query))


def list_masters(db: Session) -> list[CpvMaster]:
    query = (
        select(CpvMaster)
        .join(CpvMaster.process)
        .options(joinedload(CpvMaster.process), selectinload(CpvMaster.all_fields))
        .order_by(Process.name, CpvMaster.name)
    )
    return list(db.scalars(query))


def _locked_process(db: Session, process_id: int) -> Process:
    """Locked, so the Email API and the CPV Masters cannot be changed against each other."""
    process = db.scalar(select(Process).where(Process.id == process_id).with_for_update())
    if process is None:
        raise ConfigError("This process does not exist. Reload the page.")
    return process


def _flush(db: Session, message: str) -> None:
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConfigError(message) from None


def _change(field: str, old: object, new: object) -> Change:
    def text(value: object) -> str | None:
        return None if value is None else str(value)

    # Settings, not customer data, so the values stay readable.
    return Change(field, text(old), text(new), contains_customer_data=False)


def _differences(before: dict[str, object], after: dict[str, object]) -> list[Change]:
    return [
        _change(field, before.get(field), after.get(field))
        for field in dict.fromkeys([*before, *after])
        if before.get(field) != after.get(field)
    ]


# --- Processes -------------------------------------------------------------------------------


def _summary(process: Process) -> dict[str, object]:
    days = ", ".join(DAY_NAMES[day - 1] for day in process.calling_days)
    hours = f"{process.calling_from:%H:%M}-{process.calling_to:%H:%M}"
    return {
        "Name": process.name,
        "Description": process.description,
        "Check DNC": "On" if process.dnc_enabled else "Off",
        "Retry count": process.retry_count,
        "Retry gap (minutes)": process.retry_gap_minutes,
        "Calling hours": f"{days} {hours}" if days else "Not set",
        "Bot process ID": process.bot_process_id,
        "Email CPV API": process.email_api.name if process.email_api else None,
    }


def _check_fields_exist(
    template: email_request.Template, master_name: str, names: set[str]
) -> None:
    missing = sorted(template.fields - names)
    if missing:
        raise ConfigError(
            f'The Email CPV API uses {{{{{missing[0]}}}}}, but the CPV Master "{master_name}" '
            "has no field with this exact name."
        )


def _check_request(raw: str, masters: Sequence[CpvMaster]) -> None:
    template = email_request.parse(raw)
    template.check_environment()
    for master in masters:
        _check_fields_exist(template, master.name, {field.name for field in master.fields})


def check_email_request(db: Session, process_id: int | None, raw: str) -> None:
    """Used by the Email API window, before the process itself is saved."""
    query = select(CpvMaster).where(CpvMaster.process_id == process_id)
    _check_request(raw, list(db.scalars(query.options(selectinload(CpvMaster.all_fields)))))


def _apply_email_api(process: Process, data: EmailApiData | None) -> bool:
    """Returns whether the request itself changed. An existing API is never removed."""
    if data is None:
        return False
    api = process.email_api
    if api is not None and api.raw_request == data.raw_request:
        api.name, api.description = data.name, data.description
        return False
    _check_request(data.raw_request, process.masters)
    if api is None:
        api = process.email_api = EmailApi()
    api.name, api.description, api.raw_request = data.name, data.description, data.raw_request
    # The last test says nothing about the new request.
    api.last_test_at = api.last_test_ok = None
    return True


def save_process(
    db: Session, admin: User, process_id: int | None, data: ProcessData, ip: str | None
) -> int:
    if data.calling_from >= data.calling_to:
        raise ConfigError("Calling hours must end later than they start.")
    if process_id is None:
        process = Process(masters=[], email_api=None)
        before: dict[str, object] = {}
    else:
        process = _locked_process(db, process_id)
        before = _summary(process)
    process.name = data.name
    process.description = data.description
    process.dnc_enabled = data.dnc_enabled
    process.retry_count = data.retry_count
    process.retry_gap_minutes = data.retry_gap_minutes
    process.calling_days = sorted(set(data.calling_days))
    process.calling_from = data.calling_from
    process.calling_to = data.calling_to
    process.bot_process_id = data.bot_process_id
    request_changed = _apply_email_api(process, data.email_api)
    db.add(process)
    _flush(db, "Another process already has this name.")

    changes = _differences(before, _summary(process))
    if request_changed:
        # The address only: the rest may contain details that should not be kept forever.
        address = email_request.parse(process.email_api.raw_request).address
        changes.append(_change("Email CPV API request", None, f"Changed: {address}"))
    if changes:
        record(
            db,
            actor_of(admin),
            AuditAction.PROCESS_CHANGED if before else AuditAction.PROCESS_CREATED,
            entity_type="process",
            entity_id=process.id,
            process_id=process.id,
            changes=changes,
            ip=ip,
        )
    wake(db, process.id)
    db.commit()
    return process.id


# --- Email CPV API test ----------------------------------------------------------------------


def _sample_values(masters: Sequence[CpvMaster], admin: User) -> dict[str, str]:
    samples = {
        FieldType.TEXT: "Sample",
        FieldType.MOBILE: "+971500000000",
        FieldType.EMAIL: admin.email,
        FieldType.CUSTOMER_NAME: "Test Customer",
        FieldType.REFERENCE: "TEST-REFERENCE",
    }
    values = {f.name: samples[FieldType(f.field_type)] for m in masters for f in m.fields}
    return values | {"case_id": "TEST", "attempt_id": str(uuid.uuid4())}


def _send(request: email_request.Request) -> tuple[int, str]:
    timeout = get_settings().email_api_timeout_seconds
    # Redirects are not followed: they could lead to a server that is not approved.
    with (
        httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client,
        client.stream(
            request.method, request.url, headers=request.headers, content=request.content
        ) as response,
    ):
        answer = b""
        for part in response.iter_bytes():
            answer += part
            if len(answer) > 2000:
                break
        return response.status_code, answer[:2000].decode(errors="replace")


def _without_keys(answer: str) -> str:
    for secret in get_settings().vendor_secrets.values():
        answer = answer.replace(secret, "••••••")
    # PostgreSQL text cannot hold this character.
    return answer.replace("\0", "")


def try_email_api(db: Session, admin: User, process_id: int, ip: str | None) -> tuple[bool, str]:
    """Really sends the request, with sample values and the Admin's own email address."""
    process = db.scalar(
        select(Process)
        .where(Process.id == process_id)
        .options(selectinload(Process.masters).selectinload(CpvMaster.all_fields))
    )
    if process is None or process.email_api is None:
        raise ConfigError("Save an Email CPV API for this process first.")
    raw = process.email_api.raw_request
    template = email_request.parse(raw)
    values = _sample_values(process.masters, admin)
    if not template.fields <= values.keys():
        raise ConfigError("Create a CPV Master for this process first. The test uses its fields.")
    request = template.fill(values)
    # Do not keep a database transaction open while waiting for another server.
    db.commit()

    started = clock.now()
    ok, status, answer = False, None, ""
    try:
        status, answer = _send(request)
        ok = 200 <= status < 300
        answer = _without_keys(answer)
        short = re.sub(r"\s+", " ", answer).strip()[:300]
        message = f"The server answered with status {status}. {short}".strip()
    except httpx.TimeoutException:
        seconds = get_settings().email_api_timeout_seconds
        message = f"The server did not answer within {seconds:g} seconds."
    except httpx.HTTPError:
        message = "The server could not be reached."
    duration = int((clock.now() - started).total_seconds() * 1000)
    db.add(
        ApiCall(
            occurred_at=started,
            api=Api.EMAIL_TEST,
            process_id=process_id,
            endpoint=template.address[:2000],
            http_status=status,
            duration_ms=duration,
            # As typed by the Admin, so with placeholders instead of keys and customer data.
            request=raw,
            response=answer if status else message,
        )
    )

    api = db.scalar(
        select(EmailApi)
        .where(EmailApi.process_id == process_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    # Someone may have changed the request while it was being tested.
    if api is not None and api.raw_request == raw:
        api.last_test_at, api.last_test_ok = started, ok
    record(
        db,
        actor_of(admin),
        AuditAction.EMAIL_API_TESTED,
        entity_type="process",
        entity_id=process_id,
        process_id=process_id,
        details={
            "endpoint": template.address,
            "duration_ms": duration,
        }
        | ({"http_status": status} if status else {}),
        ip=ip,
    )
    db.commit()
    return ok, message


# --- CPV Masters -----------------------------------------------------------------------------


def _check_fields(fields: Sequence[FieldData]) -> None:
    seen: set[str] = set()
    for field in fields:
        name = field.name.lower()
        if name in RESERVED_NAMES:
            raise ConfigError(f'"{field.name}" is used by the system. Choose another field name.')
        if name in seen:
            raise ConfigError(f'The field "{field.name}" appears twice.')
        seen.add(name)
    counts = {type_: sum(field.type is type_ for field in fields) for type_ in FieldType}
    for type_ in (FieldType.MOBILE, FieldType.CUSTOMER_NAME):
        if counts[type_] != 1:
            raise ConfigError(f"Exactly one field must have the type {TYPE_LABELS[type_]}.")
    for type_ in (FieldType.EMAIL, FieldType.REFERENCE):
        if counts[type_] > 1:
            raise ConfigError(f"Only one field can have the type {TYPE_LABELS[type_]}.")


def _master_summary(master: CpvMaster) -> dict[str, object]:
    fields = {
        f"Field: {field.name}": TYPE_LABELS[FieldType(field.field_type)]
        + (", masked" if field.is_masked else "")
        for field in master.fields
    }
    details = {
        "Name": master.name,
        "Description": master.description,
        "Bot campaign ID": master.bot_campaign_id,
        "Bot file name": master.bot_file_name,
        "Bot card name": master.bot_card_name_field,
        "Bot sales agent": master.bot_sales_agent_field,
        "Bot agent code": master.bot_agent_code_field,
    }
    return details | fields


def _apply_fields(master: CpvMaster, fields: Sequence[FieldData]) -> None:
    existing = {field.name: field for field in master.all_fields}
    for field in master.all_fields:
        field.is_removed = True
    for position, data in enumerate(fields):
        # A field that was removed earlier comes back as the same field.
        field = existing.get(data.name)
        if field is None:
            field = CpvMasterField(name=data.name)
            master.all_fields.append(field)
        field.field_type = data.type
        field.is_masked = data.masked
        field.sort_order = position
        field.is_removed = False


def save_master(
    db: Session, admin: User, master_id: int | None, data: MasterData, ip: str | None
) -> int:
    _check_fields(data.fields)
    names = {field.name for field in data.fields}
    for used in (data.bot_card_name_field, data.bot_sales_agent_field, data.bot_agent_code_field):
        if used is not None and used not in names:
            raise ConfigError(f'The bot call uses the field "{used}", which does not exist.')
    process = _locked_process(db, data.process_id)
    if master_id is None:
        master = CpvMaster(process_id=process.id, all_fields=[])
        before: dict[str, object] = {}
    else:
        master = db.get(CpvMaster, master_id)
        if master is None:
            raise ConfigError("This CPV Master does not exist. Reload the page.")
        if master.process_id != process.id:
            raise ConfigError("A CPV Master cannot be moved to another process.")
        before = _master_summary(master)
    if process.email_api is not None:
        template = email_request.parse(process.email_api.raw_request)
        _check_fields_exist(template, data.name, {field.name for field in data.fields})

    master.name = data.name
    master.description = data.description
    master.bot_campaign_id = data.bot_campaign_id
    master.bot_file_name = data.bot_file_name
    master.bot_card_name_field = data.bot_card_name_field
    master.bot_sales_agent_field = data.bot_sales_agent_field
    master.bot_agent_code_field = data.bot_agent_code_field
    _apply_fields(master, data.fields)
    db.add(master)
    _flush(db, "This process already has a CPV Master with this name.")

    changes = _differences(before, _master_summary(master))
    if changes:
        record(
            db,
            actor_of(admin),
            AuditAction.CPV_MASTER_CHANGED if before else AuditAction.CPV_MASTER_CREATED,
            entity_type="cpv_master",
            entity_id=master.id,
            process_id=process.id,
            changes=changes,
            ip=ip,
        )
    wake(db, process.id)
    db.commit()
    return master.id
