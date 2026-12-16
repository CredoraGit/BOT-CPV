"""The only place the code asks for the time, so tests can move the clock."""

from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC)
