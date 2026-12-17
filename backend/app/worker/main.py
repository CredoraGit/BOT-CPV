"""Background worker: moves cases along, with several cases at the same time."""

import logging
import signal
import tempfile
import threading
import traceback
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from app.core.database import get_session_factory
from app.core.heartbeat import WORKER, beat
from app.services import alerts, daily_stats
from app.workflow import engine

log = logging.getLogger("app.worker")
HEARTBEAT_SECONDS = 10
IDLE_SECONDS = 1
# Most of the time is spent waiting for the DNC service and the calling system.
THREADS = 8
# Docker's health check looks at the age of this file, which costs almost no CPU.
ALIVE_FILE = Path(tempfile.gettempdir()) / "worker-alive"


def work_once() -> bool:
    """Does one action. False if nothing was due."""
    with get_session_factory()() as db:
        claimed = engine.claim(db)
        if claimed is None:
            return False
        try:
            engine.run(db, claimed)
        except Exception as error:
            # The case becomes due again later. Error texts may hold customer data.
            place = traceback.extract_tb(error.__traceback__)[-1]
            log.error(
                "Case %s failed: %s in %s line %s",
                claimed.case_id,
                type(error).__name__,
                place.name,
                place.lineno,
            )
        return True


def work(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            busy = work_once()
        except SQLAlchemyError as error:
            log.error("Database problem (%s)", type(error).__name__)
            busy = False
        if not busy:
            stop.wait(IDLE_SECONDS)


def run(stop: threading.Event, interval: float = HEARTBEAT_SECONDS) -> None:
    log.info("Worker started")
    threads = [threading.Thread(target=work, args=(stop,)) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    woken = False
    nightly = daily_stats.Nightly()
    while not stop.is_set():
        try:
            with get_session_factory().begin() as db:
                beat(db, WORKER)
                if not woken:
                    # Settings in .env may have been filled in before this start.
                    engine.wake(db)
            woken = True
            ALIVE_FILE.touch()
        except SQLAlchemyError as exc:
            # Keep running: the database may be restarting.
            log.error("Heartbeat failed (%s)", type(exc).__name__)
        try:
            with get_session_factory()() as db:
                alerts.check(db)
        except Exception as exc:
            # A problem with an alert must never stop the work itself.
            log.error("Alerts could not be checked (%s)", type(exc).__name__)
        try:
            with get_session_factory()() as db:
                nightly.check(db)
        except Exception as exc:
            log.error("Daily totals could not be saved (%s)", type(exc).__name__)
        stop.wait(interval)
    for thread in threads:
        thread.join()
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
