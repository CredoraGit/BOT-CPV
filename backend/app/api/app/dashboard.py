"""The dashboard and its Excel export. Only numbers, and only of the person's own processes."""

from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from app.api.app.cases import CurrentAccess
from app.api.app.deps import ClientIp, Db, SignedInUser
from app.core import clock
from app.core.errors import Refused
from app.core.settings import get_settings
from app.models import Process
from app.services import config, dashboard
from app.services.audit import AuditAction, record
from app.services.auth import actor_of
from app.services.daily_stats import today
from app.services.dashboard import Figures, Period
from app.services.spreadsheet import MEDIA_TYPE, Percent, Spreadsheet

router = APIRouter(prefix="/dashboard")
RangeName = Literal["today", "7d", "30d", "custom"]
DAYS = {"today": 1, "7d": 7, "30d": 30}


def chosen_period(
    range_: Annotated[RangeName, Query(alias="range")] = "today",
    start: date | None = None,
    end: date | None = None,
) -> Period:
    if range_ != "custom":
        return Period(today() - timedelta(days=DAYS[range_] - 1), today())
    if start is None or end is None:
        raise Refused("Choose both dates.")
    if start > end:
        raise Refused("The first date must not be after the last date.")
    if end > today():
        raise Refused("The last date is in the future.")
    if (end - start).days >= dashboard.MAX_DAYS:
        raise Refused("Choose at most one year.")
    return Period(start, end)


class View:
    """What the person chose, limited to what they may see."""

    def __init__(
        self,
        db: Db,
        access: CurrentAccess,
        period: Annotated[Period, Depends(chosen_period)],
        process_id: int | None = None,
    ) -> None:
        self.allowed = [p for p in config.list_processes(db) if p.id in access.processes]
        self.processes: list[Process] = [
            process for process in self.allowed if process_id in (None, process.id)
        ]
        if process_id is not None and not self.processes:
            raise HTTPException(404, "This process was not found.")
        self.access, self.period, self.process_id = access, period, process_id
        self.name = "All processes" if process_id is None else self.processes[0].name
        self.figures: Figures = dashboard.figures(db, self.processes, process_id, period)


ChosenView = Annotated[View, Depends()]


class Choice(BaseModel):
    id: int
    name: str


class RowOut(BaseModel):
    name: str
    master_id: int | None
    dnc_enabled: bool
    figures: dict[str, list[int]]


class CallsOut(BaseModel):
    connect_rate: float | None
    average_seconds: float | None
    per_case: float | None


class AttentionOut(BaseModel):
    kind: str
    count: int
    text: str
    master_id: int | None


class HealthOut(BaseModel):
    name: str
    state: str
    text: str
    average_ms: int | None
    ticks: list[str]


class DashboardOut(BaseModel):
    updated_at: datetime
    # Empty for all processes.
    process_id: int | None
    processes: list[Choice]
    start: date
    end: date
    by_hour: bool
    moments: list[date] | list[int]
    rows: list[RowOut]
    previous_received: int
    previous_verified: int
    dnc_limit_percent: float
    calls: CallsOut
    retries_queued: int
    attention: list[AttentionOut]
    health: list[HealthOut]


@router.get("")
def show(db: Db, view: ChosenView) -> DashboardOut:
    figures = view.figures
    return DashboardOut(
        updated_at=clock.now(),
        process_id=view.process_id,
        processes=[Choice(id=process.id, name=process.name) for process in view.allowed],
        start=view.period.start,
        end=view.period.end,
        by_hour=figures.by_hour,
        moments=figures.moments,
        rows=[RowOut(**asdict(row)) for row in figures.rows],
        previous_received=figures.previous_received,
        previous_verified=figures.previous_verified,
        dnc_limit_percent=get_settings().dnc_limit_percent,
        calls=CallsOut(**asdict(figures.calls)),
        retries_queued=dashboard.now_running(db, view.processes).retries_queued,
        attention=[
            AttentionOut(**asdict(item)) for item in dashboard.attention(db, view.processes)
        ],
        health=[
            HealthOut(**asdict(line))
            for line in dashboard.health(db, view.access, view.processes, view.process_id)
        ],
    )


# --- Export ----------------------------------------------------------------------------------

COLUMNS = {
    "received": "Received",
    "verified": "Verified",
    "progress": "Bot in progress",
    "review": "Manual review",
    "email": "Email CPV",
    "tech": "Tech error",
    "dnc": "DNC hits",
}


def _numbers(total) -> list:
    """One row of the export. `total` gives the number of a figure."""
    received = total("received")
    rate = Percent(total("verified") / received) if received else None
    return [*(total(figure) for figure in COLUMNS), rate]


@router.get("/export")
def export(db: Db, user: SignedInUser, ip: ClientIp, view: ChosenView) -> Response:
    figures, period = view.figures, view.period
    calls = figures.calls
    headings = [*((name, 16) for name in COLUMNS.values()), ("Verified rate", 14)]
    book = Spreadsheet()
    rate = calls.connect_rate
    summary = [
        ("Process", view.name),
        ("From", period.start),
        ("To", period.end),
        ("Exported (Dubai time)", clock.now().astimezone(clock.GST).replace(tzinfo=None)),
        *zip([*COLUMNS.values(), "Verified rate"], _numbers(figures.total), strict=True),
        ("Call connect rate", None if rate is None else Percent(rate)),
        ("Average bot call (seconds)", calls.average_seconds and round(calls.average_seconds)),
        ("Attempts per case", calls.per_case and round(calls.per_case, 2)),
    ]
    book.add_sheet("Summary", [("Figure", 28), ("Value", 22)], summary)
    by = "Process" if view.process_id is None else "CPV Master"
    rows = [[row.name, *_numbers(row.total)] for row in figures.rows]
    book.add_sheet(f"By {by}", [(by, 30), *headings], rows)
    trend = [
        [
            f"{moment:02}:00" if figures.by_hour else moment,
            *_numbers(lambda f, at=at: sum(row.figures[f][at] for row in figures.rows)),
        ]
        for at, moment in enumerate(figures.moments)
    ]
    moment = "Hour received" if figures.by_hour else "Day received"
    book.add_sheet("Trend", [(moment, 16), *headings], trend)

    record(
        db,
        actor_of(user),
        AuditAction.REPORT_EXPORTED,
        entity_type="dashboard",
        process_id=view.process_id,
        details={
            "row_count": len(rows),
            "filters": ["period"] if view.process_id is None else ["period", "process"],
        },
        ip=ip,
    )
    content = book.content()
    db.commit()
    name = f"cpv-dashboard-{period.start}-to-{period.end}.xlsx"
    return Response(
        content,
        media_type=MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
