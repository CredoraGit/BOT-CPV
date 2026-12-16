from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import migrate
from app.api.app.auth import attempts
from app.core import clock
from app.core.database import get_session_factory
from app.main import app
from app.models import Process, ServiceHeartbeat, User, UserProcessAccess, UserSession


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    migrate.main()


@pytest.fixture
def db() -> Iterator[Session]:
    """A session using the same restricted login as the real application."""
    with get_session_factory()() as session:
        for model in (UserSession, UserProcessAccess, User, Process, ServiceHeartbeat):
            session.execute(delete(model))
        session.commit()
        yield session


@pytest.fixture
def client(db: Session) -> TestClient:
    attempts.reset()
    # https, because the session cookie is only sent over a secure connection.
    return TestClient(app, base_url="https://testserver", headers={"X-Requested-With": "cpv"})


class Clock:
    def __init__(self) -> None:
        self.ahead = timedelta()

    def move(self, **time: float) -> None:
        self.ahead += timedelta(**time)


@pytest.fixture
def moving_clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    moving = Clock()
    monkeypatch.setattr(clock, "now", lambda: datetime.now(UTC) + moving.ahead)
    return moving
