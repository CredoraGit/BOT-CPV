"""Signing in: password, then authenticator code, then (first time) new password and MFA setup."""

import hashlib
import hmac
import secrets
from datetime import timedelta
from enum import StrEnum

import pyotp
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, joinedload

from app.core import clock
from app.core.errors import Refused
from app.core.passwords import hash_password, password_matches, password_problem
from app.models import User, UserSession
from app.services.audit import ANONYMOUS, Actor, ActorType, AuditAction, record

MAX_FAILED_LOGINS = 5
LOCK_TIME = timedelta(minutes=15)
IDLE_TIME = timedelta(minutes=15)
SESSION_TIME = timedelta(hours=10)
# Time allowed to finish signing in after the password was accepted.
SIGN_IN_TIME = timedelta(minutes=10)
TEMP_PASSWORD_TIME = timedelta(days=7)
CODE_SECONDS = 30

WRONG_LOGIN = (
    "Email or password is incorrect, or the account is locked. "
    "An account locks for 15 minutes after 5 failed attempts."
)
WRONG_CODE = "That code is not correct or was already used. Wait for the next code and try again."


class AuthError(Refused):
    """Signing in was refused."""


class Step(StrEnum):
    """What the person has to do next."""

    LOGIN = "LOGIN"
    MFA = "MFA"
    NEW_PASSWORD = "NEW_PASSWORD"  # noqa: S105
    MFA_SETUP = "MFA_SETUP"
    DONE = "DONE"


def actor_of(user: User) -> Actor:
    return Actor(ActorType.USER, user.full_name, user.id)


def next_step(session: UserSession) -> Step:
    user = session.user
    # An existing authenticator is always checked before anything can be changed.
    if user.mfa_enabled and not session.mfa_verified:
        return Step.MFA
    if user.must_change_password:
        return Step.NEW_PASSWORD
    if not user.mfa_enabled:
        return Step.MFA_SETUP
    return Step.DONE


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _is_locked(user: User) -> bool:
    return user.locked_until is not None and user.locked_until > clock.now()


def _note_failure(db: Session, user: User, ip: str | None) -> None:
    """Count a wrong password or code. The caller commits."""
    user.failed_logins += 1
    record(db, ANONYMOUS, AuditAction.LOGIN_FAILED, entity_type="user", entity_id=user.id, ip=ip)
    if user.failed_logins >= MAX_FAILED_LOGINS:
        user.failed_logins = 0
        user.locked_until = clock.now() + LOCK_TIME
        record(
            db, ANONYMOUS, AuditAction.ACCOUNT_LOCKED, entity_type="user", entity_id=user.id, ip=ip
        )


def login(db: Session, email: str, password: str, ip: str | None) -> tuple[UserSession, str]:
    """Check the password and start a session that still needs the authenticator code."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    matches = password_matches(user.password_hash if user else None, password)

    if user is None or not user.is_active or _is_locked(user):
        # The typed email is not stored: people sometimes type their password there.
        entity = {} if user is None else {"entity_type": "user", "entity_id": user.id}
        record(db, ANONYMOUS, AuditAction.LOGIN_FAILED, ip=ip, **entity)
        db.commit()
        raise AuthError(WRONG_LOGIN)
    if not matches:
        _note_failure(db, user, ip)
        db.commit()
        raise AuthError(WRONG_LOGIN)
    if user.temp_password_expires_at is not None and user.temp_password_expires_at <= clock.now():
        record(
            db, ANONYMOUS, AuditAction.LOGIN_FAILED, entity_type="user", entity_id=user.id, ip=ip
        )
        db.commit()
        raise AuthError("This temporary password has expired. Ask an Admin for a new one.")

    # failed_logins is cleared only after the code is accepted. Otherwise someone who knows the
    # password could sign in again and again to get unlimited guesses at the code.
    db.execute(delete(UserSession).where(UserSession.expires_at <= clock.now()))
    token = secrets.token_urlsafe(32)
    session = UserSession(
        user=user,
        token_hash=_hash_token(token),
        mfa_verified=False,
        created_at=clock.now(),
        last_seen_at=clock.now(),
        expires_at=clock.now() + SIGN_IN_TIME,
    )
    db.add(session)
    db.commit()
    return session, token


def _delete_session(db: Session, session: UserSession) -> None:
    # Plain DELETE: harmless if another request has already removed it.
    db.execute(delete(UserSession).where(UserSession.id == session.id))


def find_session(db: Session, token: str | None, *, background: bool) -> UserSession | None:
    """The valid session for this browser. Background refreshes do not count as activity."""
    if not token:
        return None
    session = db.scalar(
        select(UserSession)
        .where(UserSession.token_hash == _hash_token(token))
        .options(joinedload(UserSession.user))
    )
    if session is None:
        return None
    current = clock.now()
    expired = session.expires_at <= current or session.last_seen_at + IDLE_TIME <= current
    if expired or not session.user.is_active:
        _delete_session(db, session)
        db.commit()
        return None
    # At most one write every 30 seconds.
    if not background and current - session.last_seen_at > timedelta(seconds=30):
        # Plain UPDATE: another request may have ended this session a moment ago.
        db.execute(
            update(UserSession).where(UserSession.id == session.id).values(last_seen_at=current)
        )
        db.commit()
    return session


def _finish_if_done(db: Session, session: UserSession, ip: str | None) -> str | None:
    """After the last step: full session time, and a new token in case the first was seen."""
    if next_step(session) is not Step.DONE:
        return None
    token = secrets.token_urlsafe(32)
    session.token_hash = _hash_token(token)
    session.expires_at = clock.now() + SESSION_TIME
    session.last_seen_at = clock.now()
    session.user.failed_logins = 0
    session.user.locked_until = None
    record(db, actor_of(session.user), AuditAction.LOGIN_SUCCEEDED, ip=ip)
    return token


def _accept_code(user: User, code: str) -> bool:
    """Accepts the current code, or the one just before or after. Each code works once."""
    if user.mfa_secret is None:
        return False
    totp = pyotp.TOTP(user.mfa_secret, interval=CODE_SECONDS)
    current = int(clock.now().timestamp()) // CODE_SECONDS
    for slot in (current - 1, current, current + 1):
        is_new = user.mfa_last_slot is None or slot > user.mfa_last_slot
        if hmac.compare_digest(totp.generate_otp(slot), code) and is_new:
            user.mfa_last_slot = slot
            return True
    return False


def _expect(session: UserSession, step: Step) -> None:
    if next_step(session) is not step:
        raise AuthError("This step is not available now. Reload the page.")


def _check_code(db: Session, session: UserSession, code: str, ip: str | None) -> None:
    user = db.get_one(User, session.user_id, with_for_update=True, populate_existing=True)
    if _is_locked(user):
        _delete_session(db, session)
        db.commit()
        raise AuthError(WRONG_LOGIN)
    if not _accept_code(user, code):
        _note_failure(db, user, ip)
        db.commit()
        raise AuthError(WRONG_CODE)


def verify_mfa(db: Session, session: UserSession, code: str, ip: str | None) -> str | None:
    _expect(session, Step.MFA)
    _check_code(db, session, code, ip)
    session.mfa_verified = True
    token = _finish_if_done(db, session, ip)
    db.commit()
    return token


def set_new_password(
    db: Session, session: UserSession, password: str, ip: str | None
) -> str | None:
    _expect(session, Step.NEW_PASSWORD)
    user = session.user
    problem = password_problem(password)
    if problem is None and password_matches(user.password_hash, password):
        problem = "Choose a password that is different from the temporary one."
    if problem:
        raise AuthError(problem)
    user.password_hash = hash_password(password)
    user.must_change_password = False
    user.temp_password_expires_at = None
    db.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.id != session.id)
    )
    record(db, actor_of(user), AuditAction.PASSWORD_CHANGED, ip=ip)
    token = _finish_if_done(db, session, ip)
    db.commit()
    return token


def mfa_setup_secret(db: Session, session: UserSession) -> str:
    """The same secret is returned until setup is finished, so reloading the page is harmless."""
    _expect(session, Step.MFA_SETUP)
    user = db.get_one(User, session.user_id, with_for_update=True, populate_existing=True)
    if user.mfa_secret is None:
        user.mfa_secret = pyotp.random_base32()
    secret = user.mfa_secret
    db.commit()
    return secret


def confirm_mfa_setup(db: Session, session: UserSession, code: str, ip: str | None) -> str | None:
    _expect(session, Step.MFA_SETUP)
    _check_code(db, session, code, ip)
    session.user.mfa_enabled = True
    session.mfa_verified = True
    record(db, actor_of(session.user), AuditAction.MFA_ENABLED, ip=ip)
    token = _finish_if_done(db, session, ip)
    db.commit()
    return token


def logout(db: Session, session: UserSession, ip: str | None) -> None:
    # Going back during sign-in is not a sign-out: the person has not fully proved who they are.
    if next_step(session) is Step.DONE:
        record(db, actor_of(session.user), AuditAction.LOGOUT, ip=ip)
    _delete_session(db, session)
    db.commit()


def end_sessions(db: Session, user: User) -> None:
    """Sign the user out everywhere. The caller commits."""
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
