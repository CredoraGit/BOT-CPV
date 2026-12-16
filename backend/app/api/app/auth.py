from typing import Annotated

import pyotp
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.app.deps import SESSION_COOKIE, ClientIp, Db, OptionalSession, StartedSession
from app.core.passwords import MAX_LENGTH
from app.core.rate_limit import RateLimiter
from app.models import Role, UserSession
from app.services import auth
from app.services.auth import Step

router = APIRouter(prefix="/auth")

# Per visitor address. The account lock protects one account; this slows guessing across many.
attempts = RateLimiter(limit=30, seconds=60)

Password = Annotated[str, Field(min_length=1, max_length=MAX_LENGTH)]


class LoginIn(BaseModel):
    email: Annotated[str, Field(max_length=254)]
    password: Password


class NewPasswordIn(BaseModel):
    password: Password


class CodeIn(BaseModel):
    code: Annotated[str, Field(pattern=r"^[0-9]{6}$")]


class Me(BaseModel):
    id: int
    name: str
    is_admin: bool
    process_count: int


class State(BaseModel):
    next_step: Step
    user: Me | None = None


class MfaSetup(BaseModel):
    secret: str
    uri: str


def _state(session: UserSession | None) -> State:
    if session is None:
        return State(next_step=Step.LOGIN)
    step = auth.next_step(session)
    if step is not Step.DONE:
        return State(next_step=step)
    user = session.user
    return State(
        next_step=step,
        user=Me(
            id=user.id,
            name=user.full_name,
            is_admin=user.role == Role.ADMIN,
            process_count=len(user.access),
        ),
    )


def _set_cookie(response: Response, token: str | None) -> None:
    if token is not None:
        response.set_cookie(
            SESSION_COOKIE, token, httponly=True, secure=True, samesite="strict", path="/api/app"
        )


def _limit(ip: str | None) -> None:
    if not attempts.allow(ip or "unknown"):
        raise HTTPException(429, "Too many attempts. Wait a minute and try again.")


@router.get("/state")
def state(session: OptionalSession) -> State:
    """What to show: the sign-in page, the next sign-in step, or the platform."""
    return _state(session)


@router.post("/login")
def login(body: LoginIn, response: Response, db: Db, ip: ClientIp) -> State:
    _limit(ip)
    session, token = auth.login(db, body.email, body.password, ip)
    _set_cookie(response, token)
    return _state(session)


@router.post("/mfa")
def verify_mfa(
    body: CodeIn, response: Response, db: Db, session: StartedSession, ip: ClientIp
) -> State:
    _limit(ip)
    _set_cookie(response, auth.verify_mfa(db, session, body.code, ip))
    return _state(session)


@router.post("/new-password")
def new_password(
    body: NewPasswordIn, response: Response, db: Db, session: StartedSession, ip: ClientIp
) -> State:
    _set_cookie(response, auth.set_new_password(db, session, body.password, ip))
    return _state(session)


@router.post("/mfa-setup")
def start_mfa_setup(db: Db, session: StartedSession) -> MfaSetup:
    secret = auth.mfa_setup_secret(db, session)
    uri = pyotp.TOTP(secret).provisioning_uri(session.user.email, issuer_name="Credora CPV")
    return MfaSetup(secret=secret, uri=uri)


@router.post("/mfa-setup/confirm")
def confirm_mfa_setup(
    body: CodeIn, response: Response, db: Db, session: StartedSession, ip: ClientIp
) -> State:
    _limit(ip)
    _set_cookie(response, auth.confirm_mfa_setup(db, session, body.code, ip))
    return _state(session)


@router.post("/logout")
def logout(response: Response, db: Db, session: OptionalSession, ip: ClientIp) -> State:
    if session is not None:
        auth.logout(db, session, ip)
    response.delete_cookie(SESSION_COOKIE, path="/api/app")
    return _state(None)
