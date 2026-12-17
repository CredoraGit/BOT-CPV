"""CPV Master setup. Every endpoint here is for Admins only."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from app.api.app.deps import AdminUser, ClientIp, Db, admin_user
from app.api.app.fields import BotId, Description, FieldName, Name
from app.api.app.processes import Saved
from app.models import FieldType
from app.services import config
from app.services.cases import MasterFigures, figures_by_master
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
    cases_today: int
    cases_to_review: int
    last_case_at: datetime | None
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
    figures = figures_by_master(db)
    none = MasterFigures()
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
            cases_today=figures.get(master.id, none).today,
            cases_to_review=figures.get(master.id, none).review,
            last_case_at=figures.get(master.id, none).last_case_at,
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


@router.post("", status_code=201)
def create_master(body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, None, body.data(), ip))


@router.put("/{master_id}")
def update_master(master_id: int, body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, master_id, body.data(), ip))
