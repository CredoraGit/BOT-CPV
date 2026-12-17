"""Which cases a person may see, and which values (plan, section 6)."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import CpvMaster, CpvMasterField, Role, User
from app.services import config


@dataclass(frozen=True)
class Access:
    is_admin: bool
    # Process -> may see masked values.
    processes: dict[int, bool]

    def sees(self, field: CpvMasterField, process_id: int) -> bool:
        return not field.is_masked or self.processes[process_id]


def access_of(db: Session, user: User) -> Access:
    if user.role == Role.ADMIN:
        return Access(True, {process.id: True for process in config.list_processes(db)})
    return Access(False, {row.process_id: row.can_view_masked for row in user.access})


def masters_for(db: Session, access: Access) -> list[CpvMaster]:
    return [m for m in config.list_masters(db) if m.process_id in access.processes]
