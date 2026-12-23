"""What people see of a case. Every value passes through here, so masking has one place."""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core import clock
from app.core.masking import mask, redact_text
from app.models import (
    AttemptState,
    BotCallAttempt,
    Case,
    CaseEvent,
    CaseStatus,
    CpvMaster,
    Disposition,
    FieldType,
    Process,
    ReviewReason,
    Transcript,
)
from app.services.access import Access
from app.services.case_history import describe, notes
from app.services.case_search import matches
from app.services.retention import deleted_soon
from app.workflow.calling_hours import next_opening

S = CaseStatus
PAGE_SIZE = 50
ACTIVITY = 8
IN_PROGRESS = (
    S.RECEIVED,
    S.DNC_CHECK,
    S.BOT_CALL_QUEUED,
    S.BOT_CALL_IN_PROGRESS,
    S.CPV_CALL_FAILED,
    S.CALLBACK_SCHEDULED,
    S.EMAIL_CPV_QUEUED,
    S.EMAIL_CPV_SENT,
)
VERIFIED = (S.CPV_SUCCESS, S.EMAIL_CPV_SUCCESS)
# The buttons above the case list (plan, section 1.1).
FILTERS: dict[str, Sequence[CaseStatus]] = {
    "all": (),
    "progress": IN_PROGRESS,
    "success": VERIFIED,
    "review": (S.MANUAL_REVIEW,),
    "retry": (S.CPV_CALL_FAILED,),
    "callback": (S.CALLBACK_SCHEDULED,),
    "email": (S.EMAIL_CPV_QUEUED, S.EMAIL_CPV_SENT),
    "tech": (S.TECH_ERROR,),
}
# From the dashboard: open cases that are deleted soon.
EXPIRING = "expiring"
LABELS = {
    S.RECEIVED: ("Received", "info"),
    S.DNC_CHECK: ("Checking DNC", "info"),
    S.BOT_CALL_QUEUED: ("Queued", "info"),
    S.BOT_CALL_IN_PROGRESS: ("Bot calling", "info"),
    S.CPV_CALL_FAILED: ("Call failed — retry", "brand"),
    S.CALLBACK_SCHEDULED: ("Callback", "callback"),
    S.EMAIL_CPV_QUEUED: ("Email CPV queued", "info"),
    S.EMAIL_CPV_SENT: ("Email CPV sent", "info"),
    S.TECH_ERROR: ("Tech error", "danger"),
    S.CPV_SUCCESS: ("CPV success", "success"),
    S.EMAIL_CPV_SUCCESS: ("Email CPV success", "success"),
}
REVIEW_LABELS = {
    ReviewReason.INVALID_DATA: "Invalid data — review",
    ReviewReason.CPV_FAILED: "CPV failed — review",
    ReviewReason.NO_EMAIL: "No email — review",
}


@dataclass(frozen=True)
class Status:
    label: str
    tone: str


@dataclass(frozen=True)
class Column:
    """One field of the CPV Master, as a column of its case list (plan v2.5)."""

    name: str
    type: str
    # Hidden for this person.
    masked: bool


@dataclass(frozen=True)
class Aging:
    """Days since the booking date; it stops on the day the case finished (D27)."""

    days: int
    closed: bool


@dataclass(frozen=True)
class Row:
    id: int
    number: str
    master_id: int
    master_name: str
    process_name: str
    name: str
    reference: str
    mobile: str
    status: Status
    updated_at: datetime
    received_at: datetime
    last_activity_at: datetime
    # Every field of the master, in the columns' order; hidden values masked.
    values: list[str]
    # "none" without a Booking date field or value, "valid" or "invalid" (D25).
    booking: str
    aging: Aging | None


# --- List ------------------------------------------------------------------------------------


def statuses(db: Session, cases: Sequence[Case], masters: dict[int, CpvMaster]) -> list[Status]:
    """Retries also show their number, such as "retry 1/2"."""
    retrying = [case.id for case in cases if case.status == S.CPV_CALL_FAILED]
    calls: dict[int, int] = {}
    if retrying:
        query = (
            select(BotCallAttempt.case_id, func.count())
            .join(Case, Case.id == BotCallAttempt.case_id)
            .where(
                Case.id.in_(retrying),
                BotCallAttempt.round_no == Case.round_no,
                BotCallAttempt.state != AttemptState.NOT_PLACED,
            )
            .group_by(BotCallAttempt.case_id)
        )
        calls = {case_id: count for case_id, count in db.execute(query)}

    def status(case: Case) -> Status:
        if case.status == S.MANUAL_REVIEW:
            return Status(REVIEW_LABELS[ReviewReason(case.review_reason)], "warning")
        label, tone = LABELS[CaseStatus(case.status)]
        if case.status == S.CPV_CALL_FAILED:
            label += f" {calls.get(case.id, 1)}/{masters[case.cpv_master_id].process.retry_count}"
        if case.status == S.CALLBACK_SCHEDULED and case.next_action_at:
            label += f" · {short_time(case.next_action_at)}"
        return Status(label, tone)

    return [status(case) for case in cases]


def short_time(at: datetime) -> str:
    """Such as "22 Dec 16:00", in Dubai time."""
    at = at.astimezone(clock.GST)
    return f"{at.day} {at:%b %H:%M}"


def value_of(case: Case, master: CpvMaster, type_: FieldType, access: Access) -> str:
    field = next((f for f in master.fields if f.field_type == type_), None)
    if field is None:
        return ""
    value = case.field_values.get(field.name, "")
    return value if access.sees(field, case.process_id) else mask(value)


def columns(master: CpvMaster, access: Access) -> list[Column]:
    return [
        Column(f.name, f.field_type, not access.sees(f, master.process_id)) for f in master.fields
    ]


def aging(case: Case) -> Aging | None:
    if case.booking_date is None:
        return None
    end = case.finished_at or clock.now()
    days = (end.astimezone(clock.GST).date() - case.booking_date).days
    return Aging(max(0, days), case.finished_at is not None)


def booking_state(case: Case, master: CpvMaster) -> str:
    field = next((f for f in master.fields if f.field_type == FieldType.BOOKING_DATE), None)
    if field is None or not case.field_values.get(field.name):
        return "none"
    return "valid" if case.booking_date else "invalid"


def rows(
    db: Session, access: Access, masters: dict[int, CpvMaster], cases: Sequence[Case]
) -> list[Row]:
    def shown(case: Case, master: CpvMaster) -> list[str]:
        values = case.field_values
        return [
            values.get(f.name, "")
            if access.sees(f, case.process_id)
            else mask(values.get(f.name, ""))
            for f in master.fields
        ]

    def row(case: Case, status: Status) -> Row:
        master = masters[case.cpv_master_id]
        return Row(
            id=case.id,
            number=case.number,
            master_id=master.id,
            master_name=master.name,
            process_name=master.process.name,
            name=value_of(case, master, FieldType.CUSTOMER_NAME, access),
            reference=value_of(case, master, FieldType.REFERENCE, access),
            mobile=value_of(case, master, FieldType.MOBILE, access),
            status=status,
            updated_at=case.updated_at,
            received_at=case.inserted_at,
            last_activity_at=case.last_activity_at,
            values=shown(case, master),
            booking=booking_state(case, master),
            aging=aging(case),
        )

    return [row(*pair) for pair in zip(cases, statuses(db, cases, masters), strict=True)]


@dataclass(frozen=True)
class Dates:
    """The date filter of the case list (plan v2.5, D26). Dubai days, both included."""

    by: str = "received"
    start: date | None = None
    end: date | None = None


def _in_dates(dates: Dates) -> list:
    if dates.by == "booking":
        column = Case.booking_date
        start, end = dates.start, dates.end
    else:
        column = Case.last_activity_at if dates.by == "last" else Case.inserted_at
        start = clock.midnight(dates.start) if dates.start else None
        end = clock.midnight(dates.end + timedelta(days=1)) if dates.end else None
    where = []
    if start is not None:
        where.append(column >= start)
    if end is not None:
        where.append(column <= end if dates.by == "booking" else column < end)
    return where


def search(
    db: Session,
    access: Access,
    masters: Iterable[CpvMaster],
    filter_: str,
    text: str,
    page: int,
    dates: Dates = Dates(),
) -> tuple[int, list[Row]]:
    """One page of the cases of these masters, the latest activity first, and how many there are."""
    by_id = {master.id: master for master in masters}
    where = [Case.cpv_master_id.in_(by_id), *_in_dates(dates)]
    if filter_ == EXPIRING:
        where.append(deleted_soon())
    elif FILTERS[filter_]:
        where.append(Case.status.in_(FILTERS[filter_]))
    if text.strip():
        seen = [(m, access.processes[m.process_id]) for m in by_id.values()]
        # Found first and sorted afterwards. Otherwise PostgreSQL may read all cases by date.
        found = select(Case.id).where(*where, matches(seen, text)).cte("found")
        where = [Case.id.in_(select(found.prefix_with("MATERIALIZED").c.id))]
    total = db.scalar(select(func.count()).select_from(Case).where(*where))
    cases = db.scalars(
        select(Case)
        .where(*where)
        .order_by(Case.last_activity_at.desc(), Case.id.desc())
        .limit(PAGE_SIZE)
        .offset(page * PAGE_SIZE)
    ).all()
    return total, rows(db, access, by_id, cases)


def latest(db: Session, access: Access, masters: Iterable[CpvMaster]) -> list[Row]:
    """Today's last changes, for the line with recent activity."""
    by_id = {master.id: master for master in masters}
    cases = db.scalars(
        select(Case)
        .where(Case.cpv_master_id.in_(by_id), Case.updated_at >= clock.start_of_today())
        .order_by(Case.updated_at.desc(), Case.id.desc())
        .limit(ACTIVITY)
    ).all()
    return rows(db, access, by_id, cases)


# --- One case --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Edit:
    field: str
    old: str
    new: str


@dataclass(frozen=True)
class HistoryLine:
    at: datetime
    by: str
    title: str
    tone: str
    notes: list[str]
    edits: list[Edit]
    comment: str | None


@dataclass(frozen=True)
class CallLine:
    number: int
    at: datetime
    result: str
    tag: str
    tone: str


@dataclass(frozen=True)
class Calls:
    """The calls of the current round, and a planned callback (plan, section 2.11)."""

    lines: list[CallLine]
    retries: str


@dataclass(frozen=True)
class Callback:
    at: datetime
    note: str | None
    outside_hours: bool


# Without the dialer's outcome (plan, D18) a call is only "Call Not Success".
NOT_SUCCESS = ("Call Not Success", "warning", "Customer not reached or not verified")
OUTCOME_TAGS = {"CONNECTED": "Answered", "NO_ANSWER": "No answer", "BUSY": "Busy"}
STATE_TAGS = {
    AttemptState.REQUESTING: ("Calling", "info"),
    AttemptState.WAITING: ("Calling", "info"),
    AttemptState.UNCERTAIN: ("No result", "neutral"),
    AttemptState.NO_RESULT: ("No result", "neutral"),
    AttemptState.NOT_PLACED: ("Not placed", "neutral"),
}


class CaseView:
    """One case as this person may see it."""

    def __init__(self, db: Session, access: Access, case: Case, master: CpvMaster) -> None:
        self.db, self.case = db, case
        self.sees_masked = access.processes[case.process_id]
        self.masked = {field.name for field in master.all_fields if field.is_masked}
        self.events = db.scalars(
            select(CaseEvent)
            .where(CaseEvent.case_id == case.id)
            .options(selectinload(CaseEvent.edits), selectinload(CaseEvent.comment))
            .order_by(CaseEvent.id)
        ).all()

    def value(self, field: str, value: str) -> str:
        return mask(value) if field in self.masked and not self.sees_masked else value

    def redact(self, text: str | None) -> str | None:
        """Free text can repeat masked values, also ones that have been corrected since."""
        if self.sees_masked:
            return text
        hidden = [value for name, value in self.case.field_values.items() if name in self.masked]
        for edit in (edit for event in self.events for edit in event.edits):
            if edit.field in self.masked:
                hidden += [edit.old_value, edit.new_value]
        return redact_text(text, hidden)

    def last_result(self) -> tuple[str | None, str | None]:
        """Failure reason and transcript of the last call that has a result."""
        found = self.db.execute(
            select(BotCallAttempt.failure_reason, Transcript.content)
            .outerjoin(Transcript)
            .where(BotCallAttempt.case_id == self.case.id, BotCallAttempt.result_at.is_not(None))
            .order_by(BotCallAttempt.id.desc())
            .limit(1)
        ).first()
        reason, transcript = found or (None, None)
        return self.redact(reason), self.redact(transcript)

    def _round(self) -> list[BotCallAttempt]:
        return list(
            self.db.scalars(
                select(BotCallAttempt)
                .where(
                    BotCallAttempt.case_id == self.case.id,
                    BotCallAttempt.round_no == self.case.round_no,
                )
                .order_by(BotCallAttempt.attempt_no)
            )
        )

    def _call_line(self, attempt: BotCallAttempt) -> CallLine:
        asked = " (customer's request)" if attempt.customer_requested else ""
        match attempt.disposition:
            case _ if attempt.result_at is None and attempt.state == AttemptState.ASSUMED:
                tag, tone, result = NOT_SUCCESS
            case _ if attempt.result_at is None or attempt.disposition is None:
                unclear = ("Not understood", "danger")
                tag, tone = STATE_TAGS.get(AttemptState(attempt.state), unclear)
                result = "Waiting for the result" if tag == "Calling" else "No usable result"
            case Disposition.SUCCESS:
                tag, tone, result = "Verified", "success", "Customer verified"
            case Disposition.FAILED:
                tag, tone = "Verification failed", "danger"
                result = self.redact(attempt.failure_reason) or "Verification failed"
            case Disposition.CALLBACK:
                tag, tone = "Call back", "callback"
                result = f"Customer asked to be called on {short_time(attempt.callback_at)}"
            case _:
                tag, tone, result = NOT_SUCCESS
                tag = OUTCOME_TAGS.get(attempt.call_outcome or "", tag)
        return CallLine(attempt.attempt_no, attempt.requested_at, result + asked, tag, tone)

    def calls(self, process: Process) -> Calls:
        attempts = self._round()
        lines = [self._call_line(attempt) for attempt in attempts]
        callback = self.callback(process)
        if callback is not None:
            lines.append(
                CallLine(
                    len(attempts) + 1,
                    callback.at,
                    "Callback at the customer's request",
                    "Planned",
                    "info",
                )
            )
        made = sum(1 for a in attempts if a.state != AttemptState.NOT_PLACED)
        used, allowed = max(made - 1, 0), process.retry_count
        retries = f"Retries used: {min(used, allowed)} of {allowed}"
        if used > allowed:
            retries += " · one extra call for a callback"
        return Calls(lines, retries)

    def callback(self, process: Process) -> Callback | None:
        """The callback the case is waiting for."""
        if self.case.status != S.CALLBACK_SCHEDULED:
            return None
        asked = next((a for a in reversed(self._round()) if a.callback_at), None)
        if asked is None:
            return None
        outside = next_opening(process, asked.callback_at) != asked.callback_at
        return Callback(asked.callback_at, self.redact(asked.callback_note), outside)

    def history(self) -> list[HistoryLine]:
        """The newest first."""
        return [self._line(event) for event in reversed(self.events)]

    def _line(self, event: CaseEvent) -> HistoryLine:
        title, tone = describe(event)
        return HistoryLine(
            at=event.occurred_at,
            by=event.triggered_by,
            title=title,
            tone=tone,
            notes=notes(event),
            edits=[
                Edit(e.field, self.value(e.field, e.old_value), self.value(e.field, e.new_value))
                for e in event.edits
            ],
            comment=self.redact(event.comment.content) if event.comment else None,
        )


# --- CPV Master page -------------------------------------------------------------------------


@dataclass(frozen=True)
class Figures:
    """Received and verified count today. The others count all open cases, also older ones."""

    received: int
    verified: int
    in_progress: int
    to_review: int
    tech_errors: int
    # Per hour, the current hour last.
    received_per_hour: list[int]
    verified_per_hour: list[int]


FIRST_HOUR = 9


def figures(db: Session, master_ids: Sequence[int]) -> tuple[int, dict[int, Figures]]:
    """The hour at which all charts start, and the figures per CPV Master."""
    today = clock.start_of_today()
    this_hour = clock.now().astimezone(clock.GST).hour

    def per_hour(time, *conditions) -> Counter[tuple[int, int]]:
        hour = func.extract("hour", func.timezone("Asia/Dubai", time)).label("hour")
        query = (
            select(Case.cpv_master_id, hour, func.count())
            .where(Case.cpv_master_id.in_(master_ids), time >= today, *conditions)
            .group_by(Case.cpv_master_id, hour)
        )
        return Counter({(master, int(h)): count for master, h, count in db.execute(query)})

    received = per_hour(Case.inserted_at)
    # Verified is final, so the last change is the moment of success.
    verified = per_hour(Case.updated_at, Case.status.in_(VERIFIED))

    def count(*status: CaseStatus):
        return func.count().filter(Case.status.in_(status))

    query = (
        select(Case.cpv_master_id, count(*IN_PROGRESS), count(S.MANUAL_REVIEW), count(S.TECH_ERROR))
        .where(Case.cpv_master_id.in_(master_ids), Case.status.not_in(VERIFIED))
        .group_by(Case.cpv_master_id)
    )
    still_open = {master: counts for master, *counts in db.execute(query)}

    used = [hour for _, hour in [*received, *verified]]
    start = min([FIRST_HOUR, max(this_hour - 1, 0), *used])
    hours = range(start, this_hour + 1)
    result = {}
    for master in master_ids:
        came = [received[master, hour] for hour in hours]
        done = [verified[master, hour] for hour in hours]
        counts = still_open.get(master, (0, 0, 0))
        result[master] = Figures(sum(came), sum(done), *counts, came, done)
    return start, result
