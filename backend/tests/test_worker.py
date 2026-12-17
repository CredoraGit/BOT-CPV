import threading
import time

from sqlalchemy.exc import OperationalError

from app.core.heartbeat import WORKER, is_alive
from app.worker import main as worker


def wait_until(check, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_worker_reports_alive_and_stops_when_asked(db, monkeypatch, tmp_path):
    alive_file = tmp_path / "alive"
    monkeypatch.setattr(worker, "ALIVE_FILE", alive_file)
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(stop, 0.05))
    thread.start()

    def alive():
        db.rollback()
        return is_alive(db, WORKER)

    try:
        assert wait_until(alive)
        assert wait_until(alive_file.exists)
    finally:
        stop.set()
        thread.join(timeout=5)
    assert not thread.is_alive()


def test_worker_survives_a_database_outage(monkeypatch, tmp_path):
    alive_file = tmp_path / "alive"
    monkeypatch.setattr(worker, "ALIVE_FILE", alive_file)
    monkeypatch.setattr(worker, "THREADS", 0)
    stop = threading.Event()
    calls = []

    def failing_factory():
        calls.append(1)
        if len(calls) == 9:
            stop.set()
        raise OperationalError("select 1", {}, Exception("down"))

    monkeypatch.setattr(worker, "get_session_factory", failing_factory)
    worker.run(stop, 0.01)
    # Three rounds, each with a heartbeat, the alerts and the daily totals.
    assert len(calls) == 9
    assert not alive_file.exists()
