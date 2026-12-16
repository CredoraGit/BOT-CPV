"""Managing users and their rights. Every change is written to the audit log."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.errors import Refused
from app.core.passwords import hash_password, new_temporary_password
from app.models import Process, Role, User, UserProcessAccess
from app.services.audit import Actor, AuditAction, Change, record
from app.services.auth import TEMP_PASSWORD_TIME, actor_of, end_sessions


class UserError(Refused):
    """The change was refused."""


@dataclass(frozen=True)
class Access:
    process_id: int
    can_view_masked: bool


@dataclass(frozen=True)
class UserData:
    name: str
    email: str
    description: str
    role: Role
    access: Sequence[Access] = ()


EMAIL_IN_USE = "Another user already has this email."


def list_users(db: Session) -> list[User]:
    query = (
        select(User)
        .options(selectinload(User.access).joinedload(UserProcessAccess.process))
        .order_by(User.is_active.desc(), User.role, User.full_name, User.id)
    )
    return list(db.scalars(query))


def list_processes(db: Session) -> list[Process]:
    return list(db.scalars(select(Process).order_by(Process.name)))


def _lock_for_change(db: Session, admin: User, user_id: int) -> User:
    """Lock all Admins and the user being changed, always in the same order.

    Two Admins can therefore not disable each other at the same moment, which would leave nobody.
    """
    rows = db.scalars(
        select(User)
        .where((User.role == Role.ADMIN) | User.id.in_([admin.id, user_id]))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if not (admin.is_active and admin.role == Role.ADMIN):
        raise UserError("You are no longer an Admin.")
    user = next((row for row in rows if row.id == user_id), None)
    if user is None:
        raise UserError("This user does not exist.")
    return user


def _access_labels(access: Sequence[UserProcessAccess], names: dict[int, str]) -> dict[str, str]:
    return {
        names[a.process_id]: "Full values" if a.can_view_masked else "Masked values" for a in access
    }


def _set_access(db: Session, user: User, data: UserData) -> list[Change]:
    """Apply the process rights and return what changed. Admins see everything and need none."""
    names = {process.id: process.name for process in list_processes(db)}
    wanted = {a.process_id: a for a in data.access} if data.role is Role.USER else {}
    if not wanted.keys() <= names.keys():
        raise UserError("A selected process does not exist. Reload the page.")
    before = _access_labels(user.access, names)
    current = {a.process_id: a for a in user.access}
    for process_id in current.keys() - wanted.keys():
        user.access.remove(current[process_id])
    for process_id, access in wanted.items():
        if process_id in current:
            current[process_id].can_view_masked = access.can_view_masked
        else:
            user.access.append(
                UserProcessAccess(process_id=process_id, can_view_masked=access.can_view_masked)
            )
    after = _access_labels(user.access, names)
    return [
        _change(f"Access: {name}", before.get(name, "None"), after.get(name, "None"))
        for name in sorted(before.keys() | after.keys())
        if before.get(name) != after.get(name)
    ]


def _change(field: str, old: str | None, new: str | None) -> Change:
    # Staff accounts, not customer data, so the values stay readable.
    return Change(field, old, new, contains_customer_data=False)


def _set_temporary_password(user: User, password: str) -> None:
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.temp_password_expires_at = clock.now() + TEMP_PASSWORD_TIME
    user.failed_logins = 0
    user.locked_until = None


def create_user(
    db: Session, actor: Actor, data: UserData, password: str, ip: str | None = None
) -> None:
    """The temporary password is stored only as a hash and cannot be shown again."""
    user = User(
        full_name=data.name,
        email=data.email.lower(),
        description=data.description,
        role=data.role,
        access=[],
    )
    _set_temporary_password(user, password)
    changes = [_change("Name", None, user.full_name), _change("Email", None, user.email)]
    changes += [_change("Role", None, data.role.value), *_set_access(db, user, data)]
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise UserError(EMAIL_IN_USE) from None
    record(
        db,
        actor,
        AuditAction.USER_CREATED,
        entity_type="user",
        entity_id=user.id,
        changes=changes,
        ip=ip,
    )
    db.commit()


def update_user(db: Session, admin: User, user_id: int, data: UserData, ip: str | None) -> None:
    user = _lock_for_change(db, admin, user_id)
    if user.id == admin.id and data.role is not Role.ADMIN:
        raise UserError("You cannot remove your own Admin role. Ask another Admin.")
    fields = [
        ("Name", "full_name", data.name),
        ("Email", "email", data.email.lower()),
        ("Description", "description", data.description),
        ("Role", "role", data.role.value),
    ]
    changes = [
        _change(label, getattr(user, attribute), new)
        for label, attribute, new in fields
        if getattr(user, attribute) != new
    ]
    changes += _set_access(db, user, data)
    if not changes:
        return
    for _, attribute, new in fields:
        setattr(user, attribute, new)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise UserError(EMAIL_IN_USE) from None
    record(
        db,
        actor_of(admin),
        AuditAction.USER_CHANGED,
        entity_type="user",
        entity_id=user.id,
        changes=changes,
        ip=ip,
    )
    db.commit()


def _other_user(db: Session, admin: User, user_id: int) -> User:
    if user_id == admin.id:
        raise UserError("You cannot do this to your own account. Ask another Admin.")
    return _lock_for_change(db, admin, user_id)


def set_active(db: Session, admin: User, user_id: int, active: bool, ip: str | None) -> None:
    user = _other_user(db, admin, user_id)
    if user.is_active == active:
        return
    user.is_active = active
    end_sessions(db, user)
    action = AuditAction.USER_ENABLED if active else AuditAction.USER_DISABLED
    record(db, actor_of(admin), action, entity_type="user", entity_id=user.id, ip=ip)
    db.commit()


def reset_password(db: Session, admin: User, user_id: int, ip: str | None) -> str:
    """Returns a new temporary password. The user's authenticator app keeps working."""
    user = _other_user(db, admin, user_id)
    password = new_temporary_password()
    _set_temporary_password(user, password)
    end_sessions(db, user)
    record(
        db,
        actor_of(admin),
        AuditAction.PASSWORD_RESET,
        entity_type="user",
        entity_id=user.id,
        ip=ip,
    )
    db.commit()
    return password


def _clear_mfa(db: Session, user: User, actor: Actor, ip: str | None) -> None:
    user.mfa_enabled = False
    user.mfa_secret = None
    user.mfa_last_slot = None
    end_sessions(db, user)
    record(db, actor, AuditAction.MFA_RESET, entity_type="user", entity_id=user.id, ip=ip)


def reset_mfa(db: Session, admin: User, user_id: int, ip: str | None) -> None:
    """The user links a new device at the next sign-in."""
    _clear_mfa(db, _other_user(db, admin, user_id), actor_of(admin), ip)
    db.commit()


def recover_admin(db: Session, actor: Actor, email: str) -> str:
    """Emergency use from the server only: new password, new MFA, and the account enabled."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    if user is None or user.role != Role.ADMIN:
        raise UserError("There is no Admin with this email.")
    password = new_temporary_password()
    _set_temporary_password(user, password)
    record(db, actor, AuditAction.PASSWORD_RESET, entity_type="user", entity_id=user.id)
    if not user.is_active:
        user.is_active = True
        record(db, actor, AuditAction.USER_ENABLED, entity_type="user", entity_id=user.id)
    _clear_mfa(db, user, actor, None)
    db.commit()
    return password
