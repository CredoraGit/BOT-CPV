"""Cases that stopped because another system failed. Admins can restart them."""

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.app.deps import AdminUser, ClientIp, Db
from app.core.settings import get_settings
from app.workflow import recovery
from app.workflow.recovery import API_NAMES, FailedApi

router = APIRouter(prefix="/tech-errors")


class GroupOut(BaseModel):
    process_id: int
    process_name: str
    api: FailedApi
    api_name: str
    count: int
    maybe_contacted: int


class CaseOut(BaseModel):
    id: int
    number: str
    process_name: str
    master_id: int
    master_name: str
    reason: str
    failed_since: datetime
    maybe_contacted: bool
    result_arrived_late: bool


class TechErrors(BaseModel):
    total: int
    groups: list[GroupOut]
    # The newest ones only.
    cases: list[CaseOut]
    alerts_ready: bool


class RestartAll(BaseModel):
    process_id: int
    api: FailedApi


class Restarted(BaseModel):
    restarted: int


@router.get("")
def list_tech_errors(db: Db, admin: AdminUser) -> TechErrors:
    groups = recovery.groups(db)
    return TechErrors(
        total=sum(group.count for group in groups),
        groups=[GroupOut(**asdict(group), api_name=API_NAMES[group.api]) for group in groups],
        cases=[CaseOut(**asdict(case)) for case in recovery.newest_cases(db)],
        alerts_ready=get_settings().alerts_ready,
    )


@router.post("/restart")
def restart_all(body: RestartAll, db: Db, admin: AdminUser, ip: ClientIp) -> Restarted:
    return Restarted(restarted=recovery.restart_all(db, admin, body.process_id, body.api, ip))


@router.post("/cases/{case_id}/restart")
def restart_case(case_id: int, db: Db, admin: AdminUser, ip: ClientIp) -> Restarted:
    recovery.restart_case(db, admin, case_id, ip)
    return Restarted(restarted=1)
