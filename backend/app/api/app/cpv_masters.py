"""CPV Master setup. Every endpoint here is for Admins only."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.app.deps import AdminUser, ClientIp, Db, admin_user
from app.api.app.fields import Description, FieldName, Name
from app.api.app.processes import Saved
from app.models import FieldType
from app.services import config

router = APIRouter(prefix="/cpv-masters", dependencies=[Depends(admin_user)])


class FieldIn(BaseModel):
    name: FieldName
    type: FieldType = FieldType.TEXT
    masked: bool = False


class MasterIn(BaseModel):
    process_id: int
    name: Name
    description: Description = ""
    fields: Annotated[list[FieldIn], Field(max_length=config.MAX_FIELDS)]

    def data(self) -> config.MasterData:
        fields = [config.FieldData(f.name, f.type, f.masked) for f in self.fields]
        return config.MasterData(self.process_id, self.name, self.description, fields)


class FieldOut(BaseModel):
    name: str
    type: FieldType
    masked: bool


class MasterOut(BaseModel):
    id: int
    process_id: int
    process_name: str
    name: str
    description: str
    fields: list[FieldOut]


class ProcessName(BaseModel):
    id: int
    name: str
    master_count: int


class MastersPage(BaseModel):
    masters: list[MasterOut]
    processes: list[ProcessName]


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
        )
        for master in config.list_masters(db)
    ]
    processes = [
        ProcessName(id=process.id, name=process.name, master_count=len(process.masters))
        for process in config.list_processes(db)
    ]
    return MastersPage(masters=masters, processes=processes)


@router.post("", status_code=201)
def create_master(body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, None, body.data(), ip))


@router.put("/{master_id}")
def update_master(master_id: int, body: MasterIn, db: Db, admin: AdminUser, ip: ClientIp) -> Saved:
    return Saved(id=config.save_master(db, admin, master_id, body.data(), ip))
