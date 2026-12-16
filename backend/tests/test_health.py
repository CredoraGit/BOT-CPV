from datetime import timedelta

from sqlalchemy import create_engine, func, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.heartbeat import MAX_AGE, WORKER, beat
from app.main import app
from app.models import ServiceHeartbeat


def test_ok_when_database_and_worker_run(client, db):
    beat(db, WORKER)
    db.commit()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "worker": "ok"}


def test_degraded_when_worker_never_started(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"


def test_degraded_when_worker_heartbeat_is_old(client, db):
    beat(db, WORKER)
    db.execute(
        update(ServiceHeartbeat).values(last_seen_at=func.now() - MAX_AGE - timedelta(seconds=1))
    )
    db.commit()
    assert client.get("/health").json()["worker"] == "down"


def test_503_without_details_when_database_is_down(client):
    broken = create_engine("postgresql+psycopg://someone:hidden-pw@127.0.0.1:1/none")

    def broken_db():
        with Session(broken) as session:
            yield session

    app.dependency_overrides[get_db] = broken_db
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"status": "down", "database": "down", "worker": "unknown"}


def test_api_docs_are_hidden_outside_development(client):
    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 404
