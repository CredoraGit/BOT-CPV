"""Writes the permanent audit log.

Entries are added to the caller's transaction: if the action is rolled back, so is its entry.
An action that fails but must still be recorded (such as a wrong password) needs its own commit.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.masking import mask_for_audit
from app.models import AuditEntry


class AuditAction(StrEnum):
    """Every action that can be recorded. Later steps add theirs here."""

    CASE_VIEWED = "CASE_VIEWED"
    CASE_EDITED = "CASE_EDITED"
    CASE_REINITIATED = "CASE_REINITIATED"
    CONFIG_CHANGED = "CONFIG_CHANGED"
    REPORT_EXPORTED = "REPORT_EXPORTED"

    LOGIN_SUCCEEDED = "LOGIN_SUCCEEDED"
    LOGIN_FAILED = "LOGIN_FAILED"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    LOGOUT = "LOGOUT"
    PASSWORD_CHANGED = "PASSWORD_CHANGED"  # noqa: S105
    MFA_ENABLED = "MFA_ENABLED"

    USER_CREATED = "USER_CREATED"
    USER_CHANGED = "USER_CHANGED"
    USER_DISABLED = "USER_DISABLED"
    USER_ENABLED = "USER_ENABLED"
    PASSWORD_RESET = "PASSWORD_RESET"  # noqa: S105
    MFA_RESET = "MFA_RESET"

    API_CLIENT_CREATED = "API_CLIENT_CREATED"
    API_CLIENT_DISABLED = "API_CLIENT_DISABLED"
    CASE_RECEIVED = "CASE_RECEIVED"

    CASES_DELETED = "CASES_DELETED"
    BACKUP_RESTORED = "BACKUP_RESTORED"

    PROCESS_CREATED = "PROCESS_CREATED"
    PROCESS_CHANGED = "PROCESS_CHANGED"
    EMAIL_API_TESTED = "EMAIL_API_TESTED"
    CPV_MASTER_CREATED = "CPV_MASTER_CREATED"
    CPV_MASTER_CHANGED = "CPV_MASTER_CHANGED"


class ActorType(StrEnum):
    SYSTEM = "SYSTEM"
    USER = "USER"
    API_CLIENT = "API_CLIENT"
    SERVER_COMMAND = "SERVER_COMMAND"
    # Someone who has not proved who they are, such as a failed sign-in.
    ANONYMOUS = "ANONYMOUS"


@dataclass(frozen=True)
class Actor:
    """Who or what did it."""

    type: ActorType
    name: str
    id: int | None = None


SYSTEM = Actor(ActorType.SYSTEM, "System")
SERVER_COMMAND = Actor(ActorType.SERVER_COMMAND, "Server command")
ANONYMOUS = Actor(ActorType.ANONYMOUS, "Not signed in")


@dataclass(frozen=True)
class Change:
    """One changed field. Values are masked unless the caller says they are safe to keep forever."""

    field: str
    old: str | None
    new: str | None
    contains_customer_data: bool = True


# Extra facts that may be stored. None of them can hold customer data:
# "filters" takes the names of the filters used, never what was typed into them.
ALLOWED_DETAILS: dict[str, type] = {
    "row_count": int,
    # The day before which deleted cases were received.
    "received_before": str,
    "filters": list,
    "endpoint": str,
    "http_status": int,
    "duration_ms": int,
}


def record(
    db: Session,
    actor: Actor,
    action: AuditAction,
    *,
    entity_type: str | None = None,
    entity_id: int | str | None = None,
    process_id: int | None = None,
    changes: Iterable[Change] = (),
    details: dict | None = None,
    ip: str | None = None,
) -> None:
    """Add one entry, or one entry per changed field."""
    for name, value in (details or {}).items():
        # Only the name is mentioned, because the value itself might be sensitive.
        if name not in ALLOWED_DETAILS or not isinstance(value, ALLOWED_DETAILS[name]):
            raise ValueError(f"Audit detail not allowed: {name}")

    def entry(**values: str | None) -> AuditEntry:
        return AuditEntry(
            actor_type=actor.type,
            actor_id=None if actor.id is None else str(actor.id),
            actor_name=actor.name,
            action=action,
            entity_type=entity_type,
            entity_id=None if entity_id is None else str(entity_id),
            process_id=process_id,
            details=details,
            ip=ip,
            **values,
        )

    def from_change(change: Change) -> AuditEntry:
        old, new = change.old, change.new
        if change.contains_customer_data:
            old, new = mask_for_audit(old), mask_for_audit(new)
        return entry(field=change.field, old_value=old, new_value=new)

    db.add_all([from_change(change) for change in changes] or [entry()])
    db.flush()
