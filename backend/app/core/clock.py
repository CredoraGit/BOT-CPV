"""The only place the code asks for the time, so tests can move the clock."""

from datetime import UTC, date, datetime, time, timedelta, timezone

# Gulf Standard Time has no summer time.
GST = timezone(timedelta(hours=4))


def now() -> datetime:
    return datetime.now(UTC)


def midnight(day: date) -> datetime:
    """The start of this day in Dubai."""
    return datetime.combine(day, time(), GST)


def start_of_today() -> datetime:
    """Midnight in Dubai."""
    return now().astimezone(GST).replace(hour=0, minute=0, second=0, microsecond=0)
