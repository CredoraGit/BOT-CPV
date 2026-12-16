import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.heartbeat import WORKER, is_alive

router = APIRouter()
log = logging.getLogger(__name__)


@router.get("/health")
def health(response: Response, db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """503 when the database is unreachable. A stopped worker is reported as "degraded"."""
    try:
        worker_alive = is_alive(db, WORKER)
    except SQLAlchemyError as exc:
        log.error("Health check: database unavailable (%s)", type(exc).__name__)
        response.status_code = 503
        return {"status": "down", "database": "down", "worker": "unknown"}
    return {
        "status": "ok" if worker_alive else "degraded",
        "database": "ok",
        "worker": "ok" if worker_alive else "down",
    }
