"""The CPV report on screen, in Excel and as CSV. Masking is the same in all three."""

from collections.abc import Iterator
from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.app.cases import CurrentAccess
from app.api.app.deps import ClientIp, Db, SignedInUser
from app.core import clock
from app.core.errors import Refused
from app.models import FieldType
from app.services import report
from app.services.access import Access, masters_for
from app.services.audit import AuditAction, record
from app.services.auth import actor_of
from app.services.dashboard import RangeName, period_of
from app.services.report import ATTEMPTS, PAGE_SIZE, Filters, Line, Report
from app.services.spreadsheet import CSV_TYPE, MEDIA_TYPE, Spreadsheet, csv_file

router = APIRouter(prefix="/reports/cpv")
# More would take longer than a browser waits.
MAX_EXPORT = 50_000


class Request(BaseModel):
    """Sent in the body, so names and numbers never end up in an address or a server log."""

    text: Annotated[str, Field(max_length=200)] = ""
    process_id: int | None = None
    master_id: int | None = None
    range: RangeName = "today"
    start: date | None = None
    end: date | None = None
    dnc: report.Dnc | None = None
    call: report.Call | None = None
    disposition: report.Disposition | None = None
    email: report.Email | None = None


class PageRequest(Request):
    page: Annotated[int, Field(ge=0, le=10_000)] = 0


def _report(db: Session, access: Access, body: Request) -> Report:
    masters = [
        master
        for master in masters_for(db, access)
        if body.process_id in (None, master.process_id) and body.master_id in (None, master.id)
    ]
    if body.master_id is not None and not masters:
        raise HTTPException(404, "This CPV Master was not found.")
    if body.process_id is not None and body.process_id not in access.processes:
        raise HTTPException(404, "This process was not found.")
    values = body.model_dump(include={"text", "process_id", "master_id", "dnc", "call"})
    values |= body.model_dump(include={"disposition", "email"})
    period = period_of(body.range, body.start, body.end)
    return Report(db, access, masters, Filters(period=period, **values))


# --- On screen -------------------------------------------------------------------------------


class MasterChoice(BaseModel):
    id: int
    name: str
    process_id: int
    process_name: str


@router.get("/choices")
def choices(db: Db, access: CurrentAccess) -> list[MasterChoice]:
    """The CPV Masters to filter on, with their process."""
    return [
        MasterChoice(
            id=master.id,
            name=master.name,
            process_id=master.process_id,
            process_name=master.process.name,
        )
        for master in masters_for(db, access)
    ]


class AttemptOut(BaseModel):
    at: datetime
    result: str


class LineOut(BaseModel):
    id: int
    number: str
    process_name: str
    master_id: int
    master_name: str
    inserted_at: datetime
    called_at: datetime | None
    dnc: str
    call: str
    disposition: str | None
    name: str
    mobile: str
    reference: str
    # In the order of the columns.
    values: list[str]
    attempts: list[AttemptOut]
    email_sent_at: datetime | None
    email: str


class SummaryOut(BaseModel):
    cases: int
    verified: int
    failed: int
    not_successful: int
    dnc_hits: int
    emails_sent: int
    tech_errors: int


class ReportOut(BaseModel):
    start: date
    end: date
    today: date
    page_size: int
    max_export: int
    summary: SummaryOut
    columns: list[str]
    lines: list[LineOut]


@router.post("")
def show(body: PageRequest, db: Db, access: CurrentAccess) -> ReportOut:
    found = _report(db, access, body)
    columns = found.screen_columns()
    period = found.filters.period
    return ReportOut(
        start=period.start,
        end=period.end,
        today=clock.start_of_today().date(),
        page_size=PAGE_SIZE,
        max_export=MAX_EXPORT,
        summary=SummaryOut(**asdict(found.summary)),
        columns=columns,
        lines=[
            LineOut(
                id=line.id,
                number=line.number,
                process_name=line.master.process.name,
                master_id=line.master.id,
                master_name=line.master.name,
                inserted_at=line.inserted_at,
                called_at=line.called_at,
                dnc=line.dnc,
                call=line.call,
                disposition=line.disposition,
                name=line.typed(FieldType.CUSTOMER_NAME),
                mobile=line.typed(FieldType.MOBILE),
                reference=line.typed(FieldType.REFERENCE),
                values=[line.values.get(column, "") for column in columns],
                attempts=[AttemptOut(**asdict(attempt)) for attempt in line.attempts],
                email_sent_at=line.email_sent_at,
                email=line.email,
            )
            for line in found.page(body.page)
        ],
    )


# --- Export ----------------------------------------------------------------------------------


class ExportRequest(Request):
    format: Literal["xlsx", "csv"]


def _local(moment: datetime | None) -> datetime | None:
    """Excel does not know time zones, so times are written as they are in Dubai."""
    return moment and moment.astimezone(clock.GST).replace(tzinfo=None, microsecond=0)


def _row(line: Line, columns: list[str]) -> list:
    attempts: list = []
    for number in range(ATTEMPTS):
        attempt = line.attempts[number] if number < len(line.attempts) else None
        attempts += [_local(attempt.at), attempt.result] if attempt else [None, None]
    return [
        line.number,
        line.master.process.name,
        _local(line.inserted_at),
        _local(line.called_at),
        line.dnc,
        line.call,
        line.disposition,
        line.master.name,
        *(line.values.get(column) for column in columns),
        *attempts,
        _local(line.email_sent_at),
        line.email,
    ]


TIME, TEXT = 19, 20


def _headings(columns: list[str]) -> list[tuple[str, int]]:
    attempts = [
        (f"Attempt {number}{what}", width)
        for number in range(1, ATTEMPTS + 1)
        for what, width in ((" time", TIME), (" result", 14))
    ]
    return [
        ("Case ID", 12),
        ("Process", 12),
        ("Inserted", TIME),
        ("Call initiated", TIME),
        ("DNC status", 12),
        ("Call status", 12),
        ("Disposition", TEXT),
        ("CPV Master", TEXT),
        *((column, TEXT) for column in columns),
        *attempts,
        ("Email sent", TIME),
        ("Email status", 12),
    ]


@router.post("/export")
def export(
    body: ExportRequest, db: Db, user: SignedInUser, access: CurrentAccess, ip: ClientIp
) -> Response:
    found = _report(db, access, body)
    total = found.summary.cases
    if total > MAX_EXPORT:
        raise Refused(
            f"{total:,} cases are too many for one file. The limit is {MAX_EXPORT:,}. "
            "Choose a shorter period or one process."
        )
    columns = found.export_columns()
    headings = _headings(columns)
    written = 0

    def rows() -> Iterator[list]:
        nonlocal written
        for line in found.all_lines():
            written += 1
            yield _row(line, columns)

    if body.format == "xlsx":
        book = Spreadsheet()
        book.add_sheet("CPV report", headings, rows())
        content, media_type = book.content(), MEDIA_TYPE
    else:
        content, media_type = csv_file([name for name, _ in headings], rows()), CSV_TYPE

    record(
        db,
        actor_of(user),
        AuditAction.REPORT_EXPORTED,
        entity_type="cpv_report",
        entity_id=body.format,
        process_id=body.process_id,
        details={"row_count": written, "filters": found.filters.names()},
        ip=ip,
    )
    # Without an audit entry there is no file.
    db.commit()
    period = found.filters.period
    name = f"cpv-report-{period.start}-to-{period.end}.{body.format}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content, media_type=media_type, headers=headers)
