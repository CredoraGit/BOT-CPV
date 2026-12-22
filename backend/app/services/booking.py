"""The booking date of a case, which its aging is counted from (plan v2.5, D24 to D28)."""

import re
from collections.abc import Iterable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Case, CpvMaster, CpvMasterField, FieldType

WRITTEN = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse(value: str) -> date | None:
    """Only YYYY-MM-DD, as Power Automate sends it (D25). Anything else is not valid."""
    value = value.strip()
    if not WRITTEN.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def field_of(fields: Iterable[CpvMasterField]) -> CpvMasterField | None:
    return next((f for f in fields if f.field_type == FieldType.BOOKING_DATE), None)


def refill(db: Session, master: CpvMaster) -> None:
    """After the Booking date field of a master was set or changed (A26)."""
    field = field_of(master.fields)
    cases = db.scalars(
        select(Case).where(Case.cpv_master_id == master.id).execution_options(yield_per=500)
    )
    for case in cases:
        case.booking_date = parse(case.field_values.get(field.name, "")) if field else None
