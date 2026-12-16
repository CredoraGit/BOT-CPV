"""Background worker. In step 1 it only reports that it is alive; jobs arrive in step 7."""

import logging
import signal
import tempfile
import threading
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app.core.database import get_session_factory
from app.core.heartbeat import WORKER, beat

log = logging.getLogger("app.worker")
HEARTBEAT_SECONDS = 10
# Docker's health check looks at the age of this file, which costs almost no CPU.
ALIVE_FILE = Path(tempfile.gettempdir()) / "worker-alive"


def run(stop: threading.Event, interval: float = HEARTBEAT_SECONDS) -> None:
    log.info("Worker started")
    while not stop.is_set():
        try:
            with get_session_factory().begin() as db:
                beat(db, WORKER)
            ALIVE_FILE.touch()
        except SQLAlchemyError as exc:
            # Keep running: the database may be restarting.
            log.error("Heartbeat failed (%s)", type(exc).__name__)
        stop.wait(interval)
    log.info("Worker stopped")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    run(stop)


if __name__ == "__main__":
    main()
