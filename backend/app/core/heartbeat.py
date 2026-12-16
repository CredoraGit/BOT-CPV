from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import ServiceHeartbeat

WORKER = "worker"
MAX_AGE = timedelta(seconds=60)


def beat(db: Session, service: str) -> None:
    db.execute(
        insert(ServiceHeartbeat)
        .values(service=service, last_seen_at=func.now())
        .on_conflict_do_update(
            index_elements=[ServiceHeartbeat.service], set_={"last_seen_at": func.now()}
        )
    )


def is_alive(db: Session, service: str) -> bool:
    # Uses the database clock on both sides, so container clocks cannot disagree.
    return (
        db.scalar(
            select(ServiceHeartbeat.service).where(
                ServiceHeartbeat.service == service,
                ServiceHeartbeat.last_seen_at > func.now() - MAX_AGE,
            )
        )
        is not None
    )
