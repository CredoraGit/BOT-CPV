"""Process screens. Every endpoint here is for Admins only."""

from datetime import datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

from app.api.app.deps import AdminUser, ClientIp, Db, admin_user
from app.api.app.fields import BotId, Description, Name
from app.core.settings import get_settings
from app.services import config
from app.services.email_request import MAX_LENGTH

router = APIRouter(prefix="/processes", dependencies=[Depends(admin_user)])

ClockTime = Annotated[time, PlainSerializer(lambda value: f"{value:%H:%M}", return_type=str)]
RawRequest = Annotated[str, StringConstraints(min_length=1, max_length=MAX_LENGTH)]


class EmailApiIn(BaseModel):
    name: Name
    description: Description = ""
    raw_request: RawRequest


class ProcessIn(BaseModel):
    name: Name
    description: Description = ""
    dnc_enabled: bool
    retry_count: Annotated[int, Field(ge=0, le=2)]
    retry_gap_minutes: Annotated[int, Field(ge=5, le=1440)]
    calling_days: Annotated[list[Annotated[int, Field(ge=1, le=7)]], Field(max_length=7)]
    calling_from: ClockTime
    calling_to: ClockTime
    bot_process_id: BotId | None = None
    email_api: EmailApiIn | None = None

    def data(self) -> config.ProcessData:
        values = dict(self)
        if self.email_api is not None:
            values["email_api"] = config.EmailApiData(**dict(self.email_api))
        return config.ProcessData(**values)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EmailApiOut(Out):
    name: str
    description: str
    raw_request: str
    last_test_at: datetime | None
    last_test_ok: bool | None


class MasterName(Out):
    id: int
    name: str


class ProcessOut(Out):
    id: int
    name: str
    description: str
    dnc_enabled: bool
    retry_count: int
    retry_gap_minutes: int
    calling_days: list[int]
    calling_from: ClockTime
    calling_to: ClockTime
    bot_process_id: int | None
    email_api: EmailApiOut | None
    masters: list[MasterName]


class ProcessesPage(BaseModel):
    processes: list[ProcessOut]
    # Shown as help in the Email API window. Names only, never the keys.
    approved_hosts: list[str]
    secret_names: list[str]


class Saved(BaseModel):
    id: int


class CheckIn(BaseModel):
    process_id: int | None = None
    raw_request: RawRequest


class TestOut(BaseModel):
    ok: bool
    message: str


@router.get("")
def list_processes(db: Db) -> ProcessesPage:
    settings = get_settings()
    return ProcessesPage(
        processes=[ProcessOut.model_validate(process) for process in config.list_processes(db)],
        approved_hosts=settings.approved_email_hosts,
        secret_names=sorted(settings.vendor_secrets),
    )


@router.post("", status_code=201)
def create_process(body: ProcessIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_process(db, admin, None, body.data(), ip))


@router.put("/{process_id}")
def update_process(
    process_id: int, body: ProcessIn, db: Db, admin: AdminUser, ip: ClientIp
) -> Saved:
    return Saved(id=config.save_process(db, admin, process_id, body.data(), ip))


@router.post("/check-email-api", status_code=204)
def check_email_api(body: CheckIn, db: Db) -> None:
    """Checks a pasted request without saving or sending it."""
    config.check_email_request(db, body.process_id, body.raw_request)


@router.post("/{process_id}/test-email-api")
def test_email_api(process_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> TestOut:
    ok, message = config.try_email_api(db, admin, process_id, ip)
    return TestOut(ok=ok, message=message)
