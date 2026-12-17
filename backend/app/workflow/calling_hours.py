from datetime import datetime, timedelta

from app.core.clock import GST
from app.models import Process


def next_opening(process: Process, now: datetime) -> datetime | None:
    """`now` itself while calls are allowed, else the next opening. None if no days are set."""
    local = now.astimezone(GST)
    for days_ahead in range(8):
        day = local.date() + timedelta(days=days_ahead)
        if day.isoweekday() not in process.calling_days:
            continue
        opens = datetime.combine(day, process.calling_from, GST)
        closes = datetime.combine(day, process.calling_to, GST)
        if opens <= now < closes:
            return now
        if now < opens:
            return opens
    return None
