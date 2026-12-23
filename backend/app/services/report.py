"""The CPV report: one line per case (plan, section 9: CPV report).

Each word in a column, such as "No answer", is decided in one place, by the database. The list, the
filters, the totals and the exports all use it, so they always agree.
"""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from typing import Literal

from sqlalchemy import Subquery, and_, case, func, select, true
from sqlalchemy.orm import Session

from app.core.masking import mask
from app.models import (
    OPEN_STATES,
    AttemptState,
    BotCallAttempt,
    CallOutcome,
    Case,
    CaseStatus,
    CpvMaster,
    DncResult,
    EmailAttempt,
    EmailState,
    FieldType,
    ReviewReason,
)
from app.models import Disposition as DispositionWord
from app.services.access import Access
from app.services.case_search import matches
from app.services.daily_stats import PLACED, starts_at
from app.services.dashboard import Period

S = CaseStatus
PAGE_SIZE = 50
# At most 1 call and 2 retries per round (plan, A5).
ATTEMPTS = 3
CHUNK = 1000

Dnc = Literal["Clear", "DNC hit", "No data", "Check off", "Not checked"]
Call = Literal[
    "Connected",
    "No answer",
    "Busy",
    "Call Not Success",
    "Call back",
    "No result",
    "Not called",
    "Queued",
    "Bot calling",
]
Disposition = Literal[
    "Verification success", "Verification failed", "Call back", "Call Not Success", "Tech error"
]
Email = Literal["Not sent", "Sent", "Failed"]

OUTCOMES = {
    CallOutcome.CONNECTED: "Connected",
    CallOutcome.NO_ANSWER: "No answer",
    CallOutcome.BUSY: "Busy",
}
# Until the dialer sends outcomes (plan, D18), the disposition says how the call went.
WITHOUT_OUTCOME = {
    DispositionWord.CALLBACK: "Call back",
    DispositionWord.SUCCESS: "Connected",
    DispositionWord.FAILED: "Connected",
    DispositionWord.NOT_SUCCESSFUL: "Call Not Success",
}


def call_label(state: str, outcome: str | None, disposition: str | None) -> str:
    """The same words as the Call status column, for one attempt."""
    if state in OPEN_STATES:
        return "In progress"
    if outcome in OUTCOMES:
        return OUTCOMES[CallOutcome(outcome)]
    if disposition == DispositionWord.CALLBACK:
        return "Call back"
    if outcome is not None:
        return "No result"
    assumed = state == AttemptState.ASSUMED and disposition is None
    return "Call Not Success" if assumed else WITHOUT_OUTCOME.get(disposition, "No result")


@dataclass(frozen=True)
class Filters:
    period: Period
    text: str = ""
    process_id: int | None = None
    master_id: int | None = None
    dnc: Dnc | None = None
    call: Call | None = None
    disposition: Disposition | None = None
    email: Email | None = None

    def names(self) -> list[str]:
        """What was filtered on, never what was typed. For the audit log."""
        used = ("text", "process_id", "master_id", "dnc", "call", "disposition", "email")
        return ["period", *(name for name in used if getattr(self, name))]


@dataclass(frozen=True)
class Attempt:
    at: datetime
    result: str


@dataclass(frozen=True)
class Line:
    id: int
    master: CpvMaster
    inserted_at: datetime
    dnc: str
    call: str
    disposition: str | None
    # Field name -> value, masked where this person may not see it.
    values: dict[str, str]
    # Of the latest round.
    attempts: list[Attempt]
    email_sent_at: datetime | None
    email: str

    @property
    def number(self) -> str:
        return f"CPV-{self.id}"

    @property
    def called_at(self) -> datetime | None:
        first = self.attempts[0] if self.attempts else None
        return first.at if first and first.result != SCHEDULED else None

    def typed(self, type_: FieldType) -> str:
        """The value of the field with this job, whatever the Admin named it."""
        return next(
            (self.values.get(f.name, "") for f in self.master.fields if f.field_type == type_), ""
        )


SCHEDULED = "Scheduled"


@dataclass(frozen=True)
class Summary:
    cases: int
    verified: int
    failed: int
    not_successful: int
    dnc_hits: int
    emails_sent: int
    tech_errors: int


class Report:
    """`masters` are the CPV Masters that were chosen, and that this person may see."""

    def __init__(
        self, db: Session, access: Access, masters: Sequence[CpvMaster], filters: Filters
    ) -> None:
        self.db, self.access, self.filters = db, access, filters
        self.masters = {master.id: master for master in masters}

    # --- Which cases ---

    @cached_property
    def _cases(self) -> Subquery:
        """The id and the words of every case that matches."""
        last = (
            select(BotCallAttempt.state, BotCallAttempt.call_outcome, BotCallAttempt.disposition)
            .where(
                BotCallAttempt.case_id == Case.id, BotCallAttempt.round_no == Case.round_no, PLACED
            )
            .order_by(BotCallAttempt.attempt_no.desc())
            .limit(1)
            .lateral("last_call")
        )
        mail = (
            select(EmailAttempt.state)
            .where(EmailAttempt.case_id == Case.id, EmailAttempt.round_no == Case.round_no)
            .order_by(EmailAttempt.requested_at.desc())
            .limit(1)
            .lateral("last_email")
        )
        dnc = case(
            (Case.dnc_status == DncResult.LISTED, "DNC hit"),
            (Case.dnc_status == DncResult.NOT_LISTED, "Clear"),
            (Case.dnc_status == DncResult.NO_DATA, "No data"),
            (
                Case.status.in_((S.RECEIVED, S.DNC_CHECK))
                | func.coalesce(Case.review_reason == ReviewReason.INVALID_DATA, False)
                | func.coalesce(Case.failure_reason.startswith("DNC_", autoescape=True), False),
                "Not checked",
            ),
            else_="Check off",
        )
        call = case(
            (last.c.state.in_(OPEN_STATES), "Bot calling"),
            *((last.c.call_outcome == outcome, label) for outcome, label in OUTCOMES.items()),
            (last.c.disposition == DispositionWord.CALLBACK, "Call back"),
            *(
                (last.c.call_outcome.is_(None) & (last.c.disposition == word), label)
                for word, label in WITHOUT_OUTCOME.items()
            ),
            (
                (last.c.state == AttemptState.ASSUMED)
                & last.c.disposition.is_(None)
                & last.c.call_outcome.is_(None),
                "Call Not Success",
            ),
            (last.c.state.is_not(None), "No result"),
            (Case.status.in_((S.RECEIVED, S.DNC_CHECK, S.BOT_CALL_QUEUED)), "Queued"),
            else_="Not called",
        )
        disposition = case(
            (Case.status == S.TECH_ERROR, "Tech error"),
            (Case.status == S.CPV_SUCCESS, "Verification success"),
            (Case.review_reason == ReviewReason.CPV_FAILED, "Verification failed"),
            (Case.status == S.CALLBACK_SCHEDULED, "Call back"),
            # Any other finished call, also when the next step already started.
            (
                last.c.state.in_((AttemptState.DONE, AttemptState.ASSUMED))
                | last.c.call_outcome.is_not(None),
                "Call Not Success",
            ),
        )
        email = case(
            (mail.c.state == EmailState.SENT, "Sent"),
            (mail.c.state.in_((EmailState.UNCERTAIN, EmailState.NOT_SENT)), "Failed"),
            else_="Not sent",
        )

        period = self.filters.period
        where = [
            Case.cpv_master_id.in_(self.masters),
            Case.inserted_at >= starts_at(period.start),
            Case.inserted_at < starts_at(period.end + timedelta(days=1)),
        ]
        if self.filters.text.strip():
            seen = [(m, self.access.processes[m.process_id]) for m in self.masters.values()]
            # Found first. Otherwise PostgreSQL may compare all cases of the period one by one.
            text = matches(seen, self.filters.text)
            found = select(Case.id).where(where[0], text).cte("found")
            where.append(Case.id.in_(select(found.prefix_with("MATERIALIZED").c.id)))
        cases = (
            select(
                Case.id,
                Case.inserted_at,
                dnc.label("dnc"),
                call.label("call"),
                disposition.label("disposition"),
                email.label("email"),
            )
            .select_from(Case)
            .outerjoin(last, true())
            .outerjoin(mail, true())
            .where(*where)
            .subquery("cases_in_report")
        )
        chosen = {name: getattr(self.filters, name) for name in ("dnc", "call")}
        chosen |= {name: getattr(self.filters, name) for name in ("disposition", "email")}
        same = [cases.c[name] == value for name, value in chosen.items() if value]
        return select(cases).where(and_(true(), *same)).subquery("report")

    @cached_property
    def summary(self) -> Summary:
        columns = self._cases.c

        def count(condition):
            return func.count().filter(condition)

        query = select(
            func.count(),
            count(columns.disposition == "Verification success"),
            count(columns.disposition == "Verification failed"),
            count(columns.disposition == "Call Not Success"),
            count(columns.dnc == "DNC hit"),
            count(columns.email == "Sent"),
            count(columns.disposition == "Tech error"),
        )
        return Summary(*self.db.execute(query).one())

    def page(self, number: int) -> list[Line]:
        """The newest first."""
        return self._lines(self._found(limit=PAGE_SIZE, offset=number * PAGE_SIZE))

    def all_lines(self) -> Iterator[Line]:
        found = self._found()
        for start in range(0, len(found), CHUNK):
            yield from self._lines(found[start : start + CHUNK])

    def _found(self, limit: int | None = None, offset: int | None = None) -> Sequence:
        columns = self._cases.c
        query = select(self._cases).order_by(columns.inserted_at.desc(), columns.id.desc())
        return self.db.execute(query.limit(limit).offset(offset)).all()

    # --- Their contents ---

    def _lines(self, found: Sequence) -> list[Line]:
        ids = [row.id for row in found]
        # Columns instead of whole objects, so a large export does not fill the memory.
        details = self.db.execute(
            select(
                Case.id, Case.cpv_master_id, Case.field_values, Case.status, Case.next_action_at
            ).where(Case.id.in_(ids))
        )
        by_id = {row.id: row for row in details}
        attempts = self._attempts(ids)
        emails = dict(
            self.db.execute(
                select(EmailAttempt.case_id, EmailAttempt.requested_at)
                .join(Case, Case.id == EmailAttempt.case_id)
                .where(
                    Case.id.in_(ids),
                    EmailAttempt.round_no == Case.round_no,
                    EmailAttempt.state == EmailState.SENT,
                )
            ).all()
        )
        lines = []
        for row in found:
            detail = by_id.get(row.id)
            if detail is None:
                # Deleted in the meantime.
                continue
            master = self.masters[detail.cpv_master_id]
            calls = attempts[row.id]
            waiting = (S.CPV_CALL_FAILED, S.CALLBACK_SCHEDULED)
            if detail.status in waiting and detail.next_action_at:
                calls = [*calls, Attempt(detail.next_action_at, SCHEDULED)]
            lines.append(
                Line(
                    id=row.id,
                    master=master,
                    inserted_at=row.inserted_at,
                    dnc=row.dnc,
                    call=row.call,
                    disposition=row.disposition,
                    values=self._values(master, detail.field_values),
                    attempts=calls[:ATTEMPTS],
                    email_sent_at=emails.get(row.id),
                    email=row.email,
                )
            )
        return lines

    def _values(self, master: CpvMaster, values: dict[str, str]) -> dict[str, str]:
        sees_masked = self.access.processes[master.process_id]
        masked = {field.name for field in master.all_fields if field.is_masked}
        return {
            name: mask(value) if name in masked and not sees_masked else value
            for name, value in values.items()
        }

    def _attempts(self, ids: Sequence[int]) -> dict[int, list[Attempt]]:
        query = (
            select(
                BotCallAttempt.case_id,
                BotCallAttempt.requested_at,
                BotCallAttempt.state,
                BotCallAttempt.call_outcome,
                BotCallAttempt.disposition,
            )
            .join(Case, Case.id == BotCallAttempt.case_id)
            .where(Case.id.in_(ids), BotCallAttempt.round_no == Case.round_no, PLACED)
            .order_by(BotCallAttempt.case_id, BotCallAttempt.attempt_no)
        )
        result = defaultdict(list)
        for case_id, at, state, outcome, disposition in self.db.execute(query):
            result[case_id].append(Attempt(at, call_label(state, outcome, disposition)))
        return result

    # --- Columns with case fields ---

    def screen_columns(self) -> list[str]:
        """All fields of one CPV Master, or the text fields that all of them have."""
        masters = list(self.masters.values())
        if self.filters.master_id is not None:
            return [field.name for field in masters[0].fields]
        # A CPV Master that is no longer used must not hide the columns of the others.
        masters = [master for master in masters if master.is_active] or masters
        if not masters:
            return []
        # These have their own columns.
        own = (FieldType.CUSTOMER_NAME, FieldType.MOBILE, FieldType.REFERENCE)
        names = [{field.name for field in m.fields if field.field_type not in own} for m in masters]
        shared = set.intersection(*names)
        return [field.name for field in masters[0].fields if field.name in shared]

    def export_columns(self) -> list[str]:
        """Every field, the removed ones last, because older cases still have values for them."""
        masters = self.masters.values()
        current = [field.name for master in masters for field in master.fields]
        removed = [f.name for master in masters for f in master.all_fields if f.is_removed]
        return list(dict.fromkeys([*current, *removed]))
