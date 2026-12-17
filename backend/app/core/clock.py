"""The only place the code asks for the time, so tests can move the clock."""

from datetime import UTC, datetime, timedelta, timezone

# Gulf Standard Time has no summer time.
GST = timezone(timedelta(hours=4))


def now() -> datetime:
    return datetime.now(UTC)


def start_of_today() -> datetime:
    """Midnight in Dubai."""
    return now().astimezone(GST).replace(hour=0, minute=0, second=0, microsecond=0)
