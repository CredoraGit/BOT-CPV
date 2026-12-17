from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.models import ServiceHeartbeat

WORKER = "worker"
# Updated when a backup was made and tested, normally once a day.
BACKUP = "backup"
BACKUP_MAX_AGE = timedelta(hours=26)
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


def last_backup(db: Session) -> datetime | None:
    return db.scalar(
        select(ServiceHeartbeat.last_seen_at).where(ServiceHeartbeat.service == BACKUP)
    )


def backup_is_late(db: Session) -> bool:
    last = last_backup(db)
    return last is None or last < clock.now() - BACKUP_MAX_AGE
