"""Docker health check for the worker container: exit code 0 = alive."""

import sys

from app.core.database import get_session_factory
from app.core.heartbeat import WORKER, is_alive

if __name__ == "__main__":
    with get_session_factory()() as db:
        sys.exit(0 if is_alive(db, WORKER) else 1)
