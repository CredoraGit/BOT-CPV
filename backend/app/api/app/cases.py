"""Cases for the people who work on them. Nobody sees more than their processes and rights."""

from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.api.app.deps import ClientIp, Db, SignedInUser
from app.core.settings import get_settings
from app.models import Case, CaseStatus, CpvMaster, FieldType, ReviewReason
from app.services import case_view
from app.services.access import Access, access_of, masters_for
from app.services.audit import AuditAction, record
from app.services.auth import actor_of
from app.workflow import review
from app.workflow.recovery import REASONS, maybe_contacted

router = APIRouter(prefix="/cases")
MAX_COMMENT = 1000
Id = Annotated[int, Path(ge=1, lt=2**63)]


def current_access(db: Db, user: SignedInUser) -> Access:
    return access_of(db, user)


CurrentAccess = Annotated[Access, Depends(current_access)]


class StatusOut(BaseModel):
    label: str
    tone: str


# --- CPV Master page -------------------------------------------------------------------------


class FiguresOut(BaseModel):
    received: int
    verified: int
    in_progress: int
    to_review: int
    tech_errors: int
    received_per_hour: list[int]
    verified_per_hour: list[int]


class MasterOut(BaseModel):
    id: int
    name: str
    figures: FiguresOut


class Lane(BaseModel):
    process_id: int
    process_name: str
    masked_hidden: bool
    masters: list[MasterOut]


class Activity(BaseModel):
    id: int
    text: str
    tone: str


class Overview(BaseModel):
    start_hour: int
    lanes: list[Lane]
    activity: list[Activity]


@router.get("/overview")
def overview(db: Db, access: CurrentAccess) -> Overview:
    masters = masters_for(db, access)
    start, figures = case_view.figures(db, [master.id for master in masters])
    lanes: dict[int, Lane] = {}
    for master in masters:
        lane = lanes.setdefault(
            master.process_id,
            Lane(
                process_id=master.process_id,
                process_name=master.process.name,
                masked_hidden=not access.processes[master.process_id],
                masters=[],
            ),
        )
        shown = FiguresOut(**asdict(figures[master.id]))
        lane.masters.append(MasterOut(id=master.id, name=master.name, figures=shown))
    activity = [
        Activity(
            id=r.id, text=f"{r.number} · {r.master_name} · {r.status.label}", tone=r.status.tone
        )
        for r in case_view.latest(db, access, masters)
    ]
    return Overview(start_hour=start, lanes=list(lanes.values()), activity=activity)


# --- List ------------------------------------------------------------------------------------


class MasterName(BaseModel):
    id: int
    name: str


class Tabs(BaseModel):
    """The CPV Master that was opened, and all of the same process."""

    name: str
    process_name: str
    masters: list[MasterName]


def _find_master(db: Session, access: Access, master_id: int) -> CpvMaster:
    master = next((m for m in masters_for(db, access) if m.id == master_id), None)
    if master is None:
        raise HTTPException(404, "This CPV Master was not found.")
    return master


@router.get("/masters/{master_id}")
def master_tabs(master_id: Id, db: Db, access: CurrentAccess) -> Tabs:
    opened = _find_master(db, access, master_id)
    return Tabs(
        name=opened.name,
        process_name=opened.process.name,
        masters=[MasterName(id=m.id, name=m.name) for m in opened.process.masters],
    )


class Search(BaseModel):
    """Sent in the body, so names and numbers never end up in an address or a server log."""

    master_id: int | None = None
    filter: Literal[
        "all", "progress", "success", "review", "retry", "callback", "email", "tech", "expiring"
    ] = "all"
    text: Annotated[str, Field(max_length=200)] = ""
    page: Annotated[int, Field(ge=0, le=10_000)] = 0
    # The date filter (plan v2.5, D26): which date, and Dubai days from and to, both included.
    date_by: Literal["received", "last", "booking"] = "received"
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def _dates_in_order(self) -> "Search":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("The first date must not be after the last date.")
        return self


class ColumnOut(BaseModel):
    name: str
    type: str
    masked: bool


class AgingOut(BaseModel):
    days: int
    closed: bool


class RowOut(BaseModel):
    id: int
    number: str
    master_id: int
    master_name: str
    process_name: str
    name: str
    reference: str
    mobile: str
    status: StatusOut
    updated_at: datetime
    received_at: datetime
    last_activity_at: datetime
    values: list[str]
    booking: str
    aging: AgingOut | None


class CaseList(BaseModel):
    total: int
    page_size: int
    cases: list[RowOut]
    # The fields of the CPV Master, when one was chosen; their values are in each row.
    columns: list[ColumnOut] | None = None


@router.post("/search")
def search(body: Search, db: Db, access: CurrentAccess) -> CaseList:
    if body.master_id is None:
        masters = masters_for(db, access)
    else:
        masters = [_find_master(db, access, body.master_id)]
    dates = case_view.Dates(body.date_by, body.date_from, body.date_to)
    total, rows = case_view.search(db, access, masters, body.filter, body.text, body.page, dates)
    cases = [RowOut(**asdict(row)) for row in rows]
    columns = None
    if body.master_id is not None:
        columns = [ColumnOut(**asdict(c)) for c in case_view.columns(masters[0], access)]
    return CaseList(total=total, page_size=case_view.PAGE_SIZE, cases=cases, columns=columns)


# --- One case --------------------------------------------------------------------------------


class FieldOut(BaseModel):
    name: str
    value: str
    masked: bool
    editable: bool


class EditOut(BaseModel):
    field: str
    old: str
    new: str


class HistoryOut(BaseModel):
    at: datetime
    by: str
    title: str
    tone: str
    notes: list[str]
    edits: list[EditOut]
    comment: str | None


class CallLineOut(BaseModel):
    number: int
    at: datetime
    result: str
    tag: str
    tone: str


class CallsOut(BaseModel):
    lines: list[CallLineOut]
    retries: str


class CallbackOut(BaseModel):
    at: datetime
    note: str | None
    outside_hours: bool


class TechErrorOut(BaseModel):
    reason: str
    maybe_contacted: bool


class CaseOut(BaseModel):
    id: int
    number: str
    master_id: int
    name: str
    reference: str
    status: StatusOut
    in_review: bool
    # Sent back when re-initiating, so nobody overwrites the work of someone else.
    round_no: int
    max_reinitiations: int
    not_allowed_because: str | None
    # Some fields can only be corrected by an Admin.
    needs_admin_for_masked: bool
    tech_error: TechErrorOut | None
    failure_reason: str | None
    fields: list[FieldOut]
    calls: CallsOut
    callback: CallbackOut | None
    transcript: str | None
    history: list[HistoryOut]


def _find(db: Session, access: Access, case_id: int) -> Case:
    """Someone else's case looks the same as one that does not exist."""
    case = db.get(Case, case_id)
    if case is None or case.process_id not in access.processes:
        raise HTTPException(404, "This case was not found.")
    return case


def _log_view(db: Session, user: SignedInUser, case: Case, ip: str | None) -> None:
    record(
        db,
        actor_of(user),
        AuditAction.CASE_VIEWED,
        entity_type="case",
        entity_id=case.number,
        process_id=case.process_id,
        ip=ip,
    )
    db.commit()


@router.get("/{case_id}")
def open_case(
    case_id: Id, request: Request, db: Db, user: SignedInUser, access: CurrentAccess, ip: ClientIp
) -> CaseOut:
    case = _find(db, access, case_id)
    if request.headers.get("X-Background") != "1":
        # Automatic refreshes of an open case are not new views.
        _log_view(db, user, case, ip)
    master = db.get_one(CpvMaster, case.cpv_master_id)
    view = case_view.CaseView(db, access, case, master)
    in_review = case.status == CaseStatus.MANUAL_REVIEW
    blocked = review.not_allowed_because(case) if in_review else None
    reason, transcript = view.last_result()
    # Older cases can still have values of fields that were removed since.
    removed = [f for f in master.all_fields if f.is_removed and case.field_values.get(f.name)]
    fields = [
        FieldOut(
            name=field.name,
            value=view.value(field.name, case.field_values.get(field.name, "")),
            masked=field.is_masked,
            editable=in_review
            and not blocked
            and not field.is_removed
            and (access.is_admin or not field.is_masked),
        )
        for field in [*master.fields, *removed]
    ]
    callback = view.callback(master.process)
    tech_error = None
    if case.status == CaseStatus.TECH_ERROR:
        tech_error = TechErrorOut(
            reason=REASONS.get(case.failure_reason, case.failure_reason),
            maybe_contacted=maybe_contacted(db, case),
        )
    return CaseOut(
        id=case.id,
        number=case.number,
        master_id=master.id,
        name=case_view.value_of(case, master, FieldType.CUSTOMER_NAME, access),
        reference=case_view.value_of(case, master, FieldType.REFERENCE, access),
        status=StatusOut(**asdict(case_view.statuses(db, [case], {master.id: master})[0])),
        in_review=in_review,
        round_no=case.round_no,
        max_reinitiations=get_settings().max_reinitiations,
        not_allowed_because=blocked,
        needs_admin_for_masked=in_review
        and not access.is_admin
        and any(field.is_masked for field in master.fields),
        tech_error=tech_error,
        failure_reason=reason if case.review_reason == ReviewReason.CPV_FAILED else None,
        fields=fields,
        calls=CallsOut(**asdict(view.calls(master.process))),
        callback=CallbackOut(**asdict(callback)) if callback else None,
        transcript=transcript,
        history=[HistoryOut(**asdict(line)) for line in view.history()],
    )


class Reinitiate(BaseModel):
    round_no: int
    # Only the fields that were changed.
    values: Annotated[dict[str, str], Field(max_length=100)] = {}
    comment: Annotated[str, Field(max_length=MAX_COMMENT)]


@router.post("/{case_id}/reinitiate", status_code=204)
def reinitiate(
    case_id: Id,
    body: Reinitiate,
    db: Db,
    user: SignedInUser,
    access: CurrentAccess,
    ip: ClientIp,
) -> None:
    _find(db, access, case_id)
    review.reinitiate(
        db,
        user,
        access,
        case_id,
        round_no=body.round_no,
        values=body.values,
        comment=body.comment,
        ip=ip,
    )
