"""The figures of the dashboard (plan, section 9: Dashboard data rules).

Cases count on the day they were received, with the status they have now. One query gives all
numbers of the page, so totals, lists and charts always match each other.
"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import Integer, Select, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core import clock, heartbeat
from app.core.errors import Refused
from app.core.settings import get_settings
from app.models import (
    OPEN_STATES,
    Api,
    ApiCall,
    BotCallAttempt,
    Case,
    CaseStatus,
    CpvMaster,
    DailyStat,
    DncResult,
    Process,
)
from app.services.access import Access
from app.services.daily_stats import (
    CALL_TOTALS,
    PLACED,
    day_of,
    first_day_with_cases,
    starts_at,
    today,
)
from app.services.retention import KEEP_DAYS, WARN_DAYS, deleted_soon
from app.workflow.calling_hours import next_opening
from app.workflow.recovery import REASONS

S = CaseStatus
# Plan, section 1.1. Every status is in exactly one group.
GROUPS: dict[str, tuple[CaseStatus, ...]] = {
    "verified": (S.CPV_SUCCESS, S.EMAIL_CPV_SUCCESS),
    "progress": (
        S.RECEIVED,
        S.DNC_CHECK,
        S.BOT_CALL_QUEUED,
        S.BOT_CALL_IN_PROGRESS,
        S.CPV_CALL_FAILED,
        S.CALLBACK_SCHEDULED,
    ),
    "review": (S.MANUAL_REVIEW,),
    "email": (S.EMAIL_CPV_QUEUED, S.EMAIL_CPV_SENT),
    "tech": (S.TECH_ERROR,),
}
GROUP_OF = {status: group for group, statuses in GROUPS.items() for status in statuses}
FIGURES = ("received", *GROUPS, "dnc")
# The hours that are always on the chart of one day.
FIRST_HOUR, LAST_HOUR = 9, 17
MAX_DAYS = 366


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def list(self) -> list[date]:
        return [self.start + timedelta(days=n) for n in range(self.days)]


RangeName = Literal["today", "7d", "30d", "custom"]
DAYS = {"today": 1, "7d": 7, "30d": 30}


def period_of(name: RangeName, start: date | None, end: date | None) -> Period:
    """The chosen days, as on the buttons of the dashboard and the report."""
    if name != "custom":
        return Period(today() - timedelta(days=DAYS[name] - 1), today())
    if start is None or end is None:
        raise Refused("Choose both dates.")
    if start > end:
        raise Refused("The first date must not be after the last date.")
    if end > today():
        raise Refused("The last date is in the future.")
    if (end - start).days >= MAX_DAYS:
        raise Refused("Choose at most one year.")
    return Period(start, end)


# (CPV Master, day or hour, figure) -> number of cases
Counts = Counter[tuple[int, date | int, str]]


def _add(counts: Counts, rows) -> None:
    for master, moment, status, cases, dnc_hits in rows:
        counts[master, moment, "received"] += cases
        counts[master, moment, GROUP_OF[CaseStatus(status)]] += cases
        counts[master, moment, "dnc"] += dnc_hits


def _received(masters: Sequence[int], period: Period, first_live: date, until: datetime | None):
    """The cases of the period that still exist."""
    start = starts_at(max(period.start, first_live))
    end = until or starts_at(period.end + timedelta(days=1))
    return (Case.cpv_master_id.in_(masters), Case.inserted_at >= start, Case.inserted_at < end)


def _saved(masters: Sequence[int], period: Period, first_live: date):
    """The days of the period whose cases were deleted."""
    return (
        DailyStat.cpv_master_id.in_(masters),
        DailyStat.day.between(period.start, min(period.end, first_live - timedelta(days=1))),
    )


def count_cases(
    db: Session,
    masters: Sequence[int],
    period: Period,
    first_live: date,
    *,
    by_hour: bool = False,
    until: datetime | None = None,
) -> Counts:
    if by_hour:
        local = func.timezone("Asia/Dubai", Case.inserted_at)
        moment = cast(func.extract("hour", local), Integer).label("moment")
    else:
        moment = day_of(Case.inserted_at).label("moment")
    hits = func.count().filter(Case.dnc_status == DncResult.LISTED)
    counts: Counts = Counter()
    live = (
        select(Case.cpv_master_id, moment, Case.status, func.count(), hits)
        .where(*_received(masters, period, first_live, until))
        .group_by(Case.cpv_master_id, moment, Case.status)
    )
    _add(counts, db.execute(live))
    if period.start < first_live:
        saved = select(
            DailyStat.cpv_master_id,
            DailyStat.day,
            DailyStat.status,
            DailyStat.cases,
            DailyStat.dnc_hits,
        ).where(*_saved(masters, period, first_live))
        _add(counts, db.execute(saved))
    return counts


@dataclass(frozen=True)
class Calls:
    """Of the cases of the period. Empty when there is nothing to calculate with."""

    connect_rate: float | None
    average_seconds: float | None
    per_case: float | None


def count_calls(db: Session, masters: Sequence[int], period: Period, first_live: date) -> Calls:
    live = (
        select(func.count(BotCallAttempt.case_id.distinct()), *CALL_TOTALS.values())
        .join(Case, Case.id == BotCallAttempt.case_id)
        .where(
            PLACED,
            *_received(masters, period, first_live, None),
            # Follows from the line above, but lets the database skip all older calls.
            BotCallAttempt.requested_at >= starts_at(period.start),
        )
    )
    sums = [func.sum(getattr(DailyStat, name)) for name in ("called_cases", *CALL_TOTALS)]
    saved: Select = select(*sums).where(*_saved(masters, period, first_live))
    totals = zip(db.execute(live).one(), db.execute(saved).one(), strict=True)
    cases, calls, answered, connected, timed, seconds = (
        int(now or 0) + int(old or 0) for now, old in totals
    )
    return Calls(
        connect_rate=connected / answered if answered else None,
        average_seconds=seconds / timed if timed else None,
        per_case=calls / cases if cases else None,
    )


# --- The figures of the page -----------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One line of the list: a process, or a CPV Master when one process is chosen."""

    name: str
    # Whose cases open on a click: of a process, the CPV Master with the most cases.
    master_id: int | None
    dnc_enabled: bool
    # Figure -> one number per hour or day.
    figures: dict[str, list[int]]

    def total(self, figure: str) -> int:
        return sum(self.figures[figure])


@dataclass(frozen=True)
class Figures:
    by_hour: bool
    moments: list[date] | list[int]
    rows: list[Row]
    # Same length of time, directly before. For today: yesterday until the same time.
    previous_received: int
    previous_verified: int
    calls: Calls

    def total(self, figure: str) -> int:
        return sum(row.total(figure) for row in self.rows)


def _hours(counts: Counts, day: date) -> list[int]:
    used = [moment for (_, moment, _), count in counts.items() if count]
    if day == today():
        last = clock.now().astimezone(clock.GST).hour
        first = min([FIRST_HOUR, max(last - 1, 0), *used])
    else:
        first, last = min([FIRST_HOUR, *used]), max([LAST_HOUR, *used])
    return list(range(first, last + 1))


def figures(
    db: Session, processes: Sequence[Process], process_id: int | None, period: Period
) -> Figures:
    """`processes` are the ones shown, so only one when `process_id` is chosen."""
    masters = [master.id for process in processes for master in process.masters]
    first_live = first_day_with_cases(db)
    # The saved totals are per day.
    by_hour = period.days == 1 and period.start >= first_live
    counts = count_cases(db, masters, period, first_live, by_hour=by_hour)
    moments = _hours(counts, period.start) if by_hour else period.list()

    def row(name: str, process: Process, parts: Sequence[CpvMaster]) -> Row:
        received = {
            master.id: sum(counts[master.id, moment, "received"] for moment in moments)
            for master in parts
        }
        return Row(
            name=name,
            master_id=max(received, key=received.__getitem__, default=None),
            dnc_enabled=process.dnc_enabled,
            figures={
                figure: [sum(counts[m.id, moment, figure] for m in parts) for moment in moments]
                for figure in FIGURES
            },
        )

    if process_id is None:
        rows = [row(process.name, process, process.masters) for process in processes]
    else:
        rows = [row(m.name, process, [m]) for process in processes for m in process.masters]

    back = timedelta(days=period.days)
    before = Period(period.start - back, period.end - back)
    until = clock.now() - back if period.end == today() else None
    previous: Counter[str] = Counter()
    for (_, _, figure), count in count_cases(db, masters, before, first_live, until=until).items():
        previous[figure] += count
    return Figures(
        by_hour=by_hour,
        moments=moments,
        rows=rows,
        previous_received=previous["received"],
        previous_verified=previous["verified"],
        calls=count_calls(db, masters, period, first_live),
    )


# --- What is going on now --------------------------------------------------------------------


@dataclass(frozen=True)
class Attention:
    kind: str
    count: int
    text: str
    master_id: int | None


def attention(db: Session, processes: Sequence[Process], is_admin: bool) -> list[Attention]:
    """All open cases, whatever period is chosen: an old case needs work as well."""
    names = {master.id: master.name for process in processes for master in process.masters}

    def waiting(status: CaseStatus, *details):
        query = (
            select(Case.cpv_master_id, func.count(), *details)
            .where(Case.cpv_master_id.in_(names), Case.status == status)
            .group_by(Case.cpv_master_id, *details)
            .order_by(func.count().desc(), Case.cpv_master_id)
        )
        return db.execute(query).all()

    def most_in(master_id: int) -> str:
        return f" · most in {names[master_id]}" if len(names) > 1 else ""

    result = []
    review: Counter[int] = Counter({master: count for master, count in waiting(S.MANUAL_REVIEW)})
    if review:
        master = review.most_common(1)[0][0]
        text = "Waiting for QA" + most_in(master)
        result.append(Attention("review", review.total(), text, master))
    tech = waiting(S.TECH_ERROR, Case.failure_reason)
    if tech:
        master, _, reason = tech[0]
        text = REASONS.get(reason, reason) + most_in(master)
        result.append(Attention("tech", sum(row[1] for row in tech), text, master))
    callbacks = waiting(S.CALLBACK_SCHEDULED)
    if callbacks:
        first = db.scalar(
            select(func.min(Case.next_action_at)).where(
                Case.cpv_master_id.in_(names), Case.status == S.CALLBACK_SCHEDULED
            )
        )
        text = "Customer asked for a later call"
        if first is not None:
            at = first.astimezone(clock.GST)
            day = "today" if at.date() == today() else f"{at.day} {at:%b}"
            text += f" · next {day} {at:%H:%M}"
        master = callbacks[0][0]
        result.append(Attention("callback", sum(row[1] for row in callbacks), text, master))
    queued = _queued(db, processes)
    if queued:
        result.append(queued)
    old = db.execute(
        select(Case.cpv_master_id, func.count())
        .where(Case.cpv_master_id.in_(names), deleted_soon())
        .group_by(Case.cpv_master_id)
        .order_by(func.count().desc(), Case.cpv_master_id)
    ).all()
    if old:
        text = f"Still open after {WARN_DAYS} days · deleted after {KEEP_DAYS}"
        result.append(Attention("expiring", sum(row[1] for row in old), text, old[0][0]))
    if is_admin and heartbeat.backup_is_late(db):
        result.append(_late_backup(db))
    return result


def _late_backup(db: Session) -> Attention:
    last = heartbeat.last_backup(db)
    if last is None:
        return Attention("backup", 0, "No backup was made yet", None)
    text = f"Days without a backup · last {last.astimezone(clock.GST):%d %b %H:%M}"
    return Attention("backup", (clock.now() - last).days, text, None)


def _queued(db: Session, processes: Sequence[Process]) -> Attention | None:
    query = (
        select(Case.process_id, func.count(), func.count(Case.next_action_at))
        .where(
            Case.process_id.in_([process.id for process in processes]),
            Case.status.in_((S.RECEIVED, S.DNC_CHECK, S.BOT_CALL_QUEUED)),
        )
        .group_by(Case.process_id)
    )
    rows = db.execute(query).all()
    if not rows:
        return None
    by_id = {process.id: process for process in processes}
    now = clock.now()
    # Cases without a next time wait for something a person has to do.
    planned = [next_opening(by_id[process], now) for process, _, timed in rows if timed]
    openings = [opening for opening in planned if opening]
    if not openings:
        text = "Waiting: settings are not complete"
    elif min(openings) == now:
        text = "Waiting for a free line"
    else:
        opens = min(openings).astimezone(clock.GST)
        day = "" if opens.date() == today() else f"{opens:%a} "
        text = f"Waiting for calling hours · opens {day}{opens:%H:%M}"
    return Attention("queued", sum(row[1] for row in rows), text, None)


@dataclass(frozen=True)
class Now:
    retries_queued: int
    live_calls: int


def now_running(db: Session, processes: Sequence[Process]) -> Now:
    ids = [process.id for process in processes]
    retries = select(func.count()).where(Case.process_id.in_(ids), Case.status == S.CPV_CALL_FAILED)
    calls = select(func.count()).where(
        BotCallAttempt.process_id.in_(ids), BotCallAttempt.state.in_(OPEN_STATES)
    )
    return Now(db.scalar(retries), db.scalar(calls))


# --- Health of the other systems -------------------------------------------------------------

TICKS = 12
TICK = timedelta(minutes=5)
# A few failures among many calls are normal.
SOME_FAIL, MOST_FAIL = 0.05, 0.5


@dataclass(frozen=True)
class Health:
    name: str
    # ok, warn, down, or idle when there is nothing to say
    state: str
    text: str
    average_ms: int | None
    # The last hour in steps of five minutes.
    ticks: list[str]


def _state(calls: int, failed: int) -> str:
    if not calls:
        return "idle"
    share = failed / calls
    return "down" if share >= MOST_FAIL else "warn" if share > SOME_FAIL else "ok"


def health(
    db: Session, access: Access, processes: Sequence[Process], process_id: int | None
) -> list[Health]:
    since = clock.now() - TICKS * TICK
    age = func.extract("epoch", ApiCall.occurred_at - since)
    tick = cast(func.floor(age / TICK.total_seconds()), Integer).label("tick")
    # What others send us wrongly is not a problem of the connection.
    failed = case(
        (ApiCall.api == Api.INBOUND_CASE, ApiCall.http_status >= 500),
        else_=or_(ApiCall.http_status.is_(None), ApiCall.http_status >= 400),
    )
    query = (
        select(
            ApiCall.api,
            tick,
            func.count(),
            func.count().filter(failed),
            func.sum(ApiCall.duration_ms),
        )
        .where(ApiCall.occurred_at >= since)
        .group_by(ApiCall.api, tick)
    )
    if process_id is not None or not access.is_admin:
        query = query.where(ApiCall.process_id.in_([process.id for process in processes]))
    found = defaultdict(list)
    for api, *numbers in db.execute(query):
        found[api].append(numbers)

    def line(name: str, apis: Sequence[Api], *, ready: bool = True, extra: str = "") -> Health:
        per_tick = defaultdict(lambda: [0, 0])
        calls = errors = total_ms = 0
        for api in apis:
            for at, count, wrong, ms in found[api]:
                per_tick[at][0] += count
                per_tick[at][1] += wrong
                calls, errors, total_ms = calls + count, errors + wrong, total_ms + int(ms)
        state = _state(calls, errors)
        text = {
            "ok": "Healthy",
            "warn": f"Degraded · {errors} of {calls} failed",
            "down": f"Failing · {errors} of {calls} failed",
            "idle": "No calls in the last hour" if ready else "Not set up on the server",
        }[state]
        return Health(
            name=name,
            state=state,
            text=text + extra,
            average_ms=round(total_ms / calls) if calls else None,
            ticks=[_state(*per_tick[number]) for number in range(TICKS)],
        )

    settings = get_settings()
    live = now_running(db, processes).live_calls
    inbound = line("Inbound (Power Automate)", [Api.INBOUND_CASE])
    last = db.scalar(
        select(func.max(Case.inserted_at)).where(
            Case.cpv_master_id.in_([m.id for process in processes for m in process.masters])
        )
    )
    if inbound.state in ("ok", "idle"):
        inbound = Health(inbound.name, inbound.state, _last_case(last), None, inbound.ticks)
    return [
        line("DNC check API", [Api.DNC_TOKEN, Api.DNC_CHECK], ready=settings.dnc_ready),
        line(
            "Bot call API",
            [Api.BOT_CALL],
            ready=settings.bot_ready,
            extra=f" · {live} {'call' if live == 1 else 'calls'} live" if live else "",
        ),
        line("Email CPV API", [Api.EMAIL_CPV]),
        inbound,
    ]


def _last_case(moment: datetime | None) -> str:
    if moment is None:
        return "No cases yet"
    minutes = int((clock.now() - moment).total_seconds() // 60)
    if minutes < 1:
        return "Last case just now"
    if minutes < 60:
        return f"Last case {minutes} min ago"
    if minutes < 48 * 60:
        return f"Last case {minutes // 60} h ago"
    return f"Last case {minutes // (24 * 60)} days ago"
