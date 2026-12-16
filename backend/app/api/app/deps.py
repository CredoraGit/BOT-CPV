"""Checks shared by every endpoint that serves the screens."""

import ipaddress
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.settings import get_settings
from app.models import Role, User, UserSession
from app.services.auth import Step, find_session, next_step

SESSION_COOKIE = "cpv_session"
Db = Annotated[Session, Depends(get_db)]


def require_app_header(request: Request) -> None:
    """Other websites cannot add this header, so they cannot act in a signed-in user's name."""
    if request.headers.get("X-Requested-With") != "cpv":
        raise HTTPException(403, "Request refused")


def client_ip(request: Request) -> str | None:
    value = request.headers.get(get_settings().client_ip_header, "")
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


ClientIp = Annotated[str | None, Depends(client_ip)]


def optional_session(request: Request, db: Db) -> UserSession | None:
    return find_session(
        db,
        request.cookies.get(SESSION_COOKIE),
        background=request.headers.get("X-Background") == "1",
    )


OptionalSession = Annotated[UserSession | None, Depends(optional_session)]


def started_session(session: OptionalSession) -> UserSession:
    """The password was accepted; signing in may not be finished."""
    if session is None:
        raise HTTPException(401, "Please sign in again.")
    return session


StartedSession = Annotated[UserSession, Depends(started_session)]


def signed_in_user(session: StartedSession) -> User:
    if next_step(session) is not Step.DONE:
        raise HTTPException(401, "Please finish signing in.")
    return session.user


SignedInUser = Annotated[User, Depends(signed_in_user)]


def admin_user(user: SignedInUser) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(403, "Only an Admin can do this.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]
