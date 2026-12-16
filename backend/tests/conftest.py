from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app import migrate
from app.core.database import get_session_factory
from app.main import app
from app.models import ServiceHeartbeat


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    migrate.main()


@pytest.fixture
def db() -> Iterator[Session]:
    """A session using the same restricted login as the real application."""
    with get_session_factory()() as session:
        session.execute(delete(ServiceHeartbeat))
        session.commit()
        yield session


@pytest.fixture
def client(db: Session) -> TestClient:
    return TestClient(app)
