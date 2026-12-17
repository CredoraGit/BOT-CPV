from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import migrate
from app.api.app import processes
from app.api.app.auth import attempts
from app.core import clock, heartbeat
from app.core.database import get_session_factory
from app.core.settings import get_settings
from app.integrations import email_cpv
from app.main import app
from app.models import (
    Alert,
    ApiCall,
    ApiClient,
    Case,
    CpvMaster,
    CpvMasterField,
    DailyStat,
    EmailApi,
    Process,
    ServiceHeartbeat,
    User,
    UserProcessAccess,
    UserSession,
)
from app.services import config, email_request
from tests.world import configure, vendor_address, world  # noqa: E402, F401

TABLES = (
    Alert,
    ApiCall,
    ApiClient,
    DailyStat,
    # Its history is deleted with it.
    Case,
    UserSession,
    UserProcessAccess,
    User,
    CpvMasterField,
    CpvMaster,
    EmailApi,
    Process,
    ServiceHeartbeat,
)


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    migrate.main()


@pytest.fixture
def db() -> Iterator[Session]:
    """A session using the same restricted login as the real application."""
    with get_session_factory()() as session:
        for model in TABLES:
            session.execute(delete(model))
        session.commit()
        yield session


@pytest.fixture
def client(db: Session) -> TestClient:
    attempts.reset()
    # https, because the session cookie is only sent over a secure connection.
    return TestClient(app, base_url="https://testserver", headers={"X-Requested-With": "cpv"})


@pytest.fixture(autouse=True)
def backup_on_time(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Otherwise every test about alerts also gets the one about the missing backup."""
    if "real_backup_check" not in request.keywords:
        monkeypatch.setattr(heartbeat, "backup_is_late", lambda db: False)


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


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Approves one vendor with one key. Call it to change these settings during a test."""
    values = {
        "email_api_hosts": "api.vendor.com",
        "email_api_secrets": SecretStr("EIB_KEY=real-key-1"),
    }

    def change(**new: object) -> None:
        values.update(new)
        settings = get_settings().model_copy(update=values)
        for module in (config, email_request, email_cpv, processes):
            monkeypatch.setattr(module, "get_settings", lambda: settings)

    change()
    return change
