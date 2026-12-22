"""CPV Master setup. Every endpoint here is for Admins only."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints

from app.api.app.deps import AdminUser, ClientIp, Db, admin_user
from app.api.app.fields import BotId, Description, FieldName, Name
from app.api.app.processes import Saved
from app.models import FieldType
from app.services import config
from app.services.cases import MasterCounts, counts_by_master
from app.workflow import recovery
from app.workflow.engine import missing_email_settings, missing_settings

router = APIRouter(prefix="/cpv-masters", dependencies=[Depends(admin_user)])


class FieldIn(BaseModel):
    name: FieldName
    type: FieldType = FieldType.TEXT
    masked: bool = False


class BotSettings(BaseModel):
    """How cases of this CPV Master are called."""

    bot_campaign_id: BotId | None = None
    # Sent exactly as typed, so spaces are kept.
    bot_file_name: Annotated[str, StringConstraints(max_length=255)] | None = None
    bot_card_name_field: str | None = None
    bot_sales_agent_field: str | None = None
    bot_agent_code_field: str | None = None


class MasterIn(BotSettings):
    process_id: int
    name: Name
    description: Description = ""
    fields: Annotated[list[FieldIn], Field(max_length=config.MAX_FIELDS)]

    def data(self) -> config.MasterData:
        fields = [config.FieldData(f.name, f.type, f.masked) for f in self.fields]
        bot = {name: getattr(self, name) or None for name in BotSettings.model_fields}
        return config.MasterData(self.process_id, self.name, self.description, fields, **bot)


class FieldOut(BaseModel):
    name: str
    type: FieldType
    masked: bool


class MasterOut(BotSettings):
    id: int
    process_id: int
    process_name: str
    name: str
    description: str
    fields: list[FieldOut]
    # Empty when calls can be placed.
    no_calls_because: str | None
    no_emails_because: str | None


class ProcessName(BaseModel):
    id: int
    name: str
    master_count: int


class MastersPage(BaseModel):
    masters: list[MasterOut]
    processes: list[ProcessName]
    tech_errors: int


@router.get("")
def list_masters(db: Db) -> MastersPage:
    masters = [
        MasterOut(
            id=master.id,
            process_id=master.process_id,
            process_name=master.process.name,
            name=master.name,
            description=master.description,
            fields=[
                FieldOut(name=f.name, type=FieldType(f.field_type), masked=f.is_masked)
                for f in master.fields
            ],
            no_calls_because=missing_settings(master.process, master),
            no_emails_because=missing_email_settings(master.process, master),
            **{name: getattr(master, name) for name in BotSettings.model_fields},
        )
        for master in config.list_masters(db)
    ]
    processes = [
        ProcessName(id=process.id, name=process.name, master_count=len(process.masters))
        for process in config.list_processes(db)
    ]
    return MastersPage(masters=masters, processes=processes, tech_errors=recovery.count(db))


class CountsOut(BaseModel):
    master_id: int
    total: int
    verified: int
    pending: int
    today: int


class Counts(BaseModel):
    """How far the cases received in the chosen days are (plan v2.6)."""

    masters: list[CountsOut]
    # Received over all CPV Masters in the chosen days.
    total: int


@router.get("/counts")
def counts(
    db: Db,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> Counts:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "The first date must not be after the last date.")
    found = counts_by_master(db, date_from, date_to)
    none = MasterCounts()
    masters = [
        CountsOut(master_id=master.id, **vars(found.get(master.id, none)))
        for master in config.list_masters(db)
    ]
    return Counts(masters=masters, total=sum(m.total for m in masters))


@router.post("", status_code=201)
def create_master(body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, None, body.data(), ip))


@router.put("/{master_id}")
def update_master(master_id: int, body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, master_id, body.data(), ip))
