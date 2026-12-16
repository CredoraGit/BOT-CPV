import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import ProgrammingError

from app.core.settings import MigrationSettings
from app.models import AuditEntry
from app.services.audit import SYSTEM, Actor, ActorType, AuditAction, Change, record

QA = Actor(ActorType.USER, "QA Manager", id=7)


@pytest.fixture
def case_id():
    """Entries cannot be removed after a test, so each test uses its own ID."""
    return uuid.uuid4().hex


def entries(db, case_id):
    query = select(AuditEntry).where(AuditEntry.entity_id == case_id).order_by(AuditEntry.id)
    return list(db.scalars(query))


def test_one_masked_entry_per_changed_field(db, case_id):
    record(
        db,
        QA,
        AuditAction.CASE_EDITED,
        entity_type="case",
        entity_id=case_id,
        process_id=3,
        changes=[
            Change("Mobile Number", "0501234123", "0501234456"),
            Change("Customer Name", "Omar Hasan", "Omar Hassan"),
            Change("Customer Email", None, "customer@example.com"),
        ],
        ip="10.0.0.5",
    )
    db.commit()
    db.expire_all()
    saved = entries(db, case_id)
    assert [(e.field, e.old_value, e.new_value) for e in saved] == [
        ("Mobile Number", "•••••• 4123", "•••••• 4456"),
        ("Customer Name", "••••••", "••••••"),
        ("Customer Email", None, "c••••••@example.com"),
    ]
    assert (saved[0].actor_type, saved[0].actor_id, saved[0].actor_name) == ("USER", "7", QA.name)
    assert str(saved[0].ip) == "10.0.0.5"
    assert saved[0].occurred_at.tzinfo is not None


def test_settings_can_be_kept_readable(db, case_id):
    change = Change("retry_count", "2", "1", contains_customer_data=False)
    record(db, QA, AuditAction.CONFIG_CHANGED, entity_id=case_id, changes=[change])
    entry = entries(db, case_id)[0]
    assert (entry.old_value, entry.new_value) == ("2", "1")


def test_entry_is_undone_together_with_a_failed_action(db, case_id):
    record(db, SYSTEM, AuditAction.CASE_VIEWED, entity_id=case_id)
    assert len(entries(db, case_id)) == 1
    db.rollback()
    assert entries(db, case_id) == []


def test_details_accept_known_facts_only(db, case_id):
    facts = {"row_count": 120, "filters": ["process", "date"]}
    record(db, QA, AuditAction.REPORT_EXPORTED, entity_id=case_id, details=facts)
    assert entries(db, case_id)[0].details == facts
    for bad in ({"search": "0501234123"}, {"filters": "0501234123"}):
        with pytest.raises(ValueError, match="not allowed") as error:
            record(db, QA, AuditAction.REPORT_EXPORTED, entity_id=case_id, details=bad)
        assert "0501234123" not in str(error.value)


CHANGES = ["UPDATE audit_log SET actor_name = 'x'", "DELETE FROM audit_log", "TRUNCATE audit_log"]


@pytest.mark.parametrize("statement", CHANGES)
def test_application_cannot_change_or_delete_entries(db, statement):
    with pytest.raises(ProgrammingError, match="permission denied"):
        db.execute(text(statement))


@pytest.mark.parametrize("statement", CHANGES)
def test_even_the_database_owner_is_refused(statement):
    engine = create_engine(MigrationSettings().owner_database_url)
    with engine.connect() as connection, pytest.raises(ProgrammingError, match="cannot be changed"):
        connection.execute(text(statement))
    engine.dispose()


def test_application_cannot_backdate_an_entry(db):
    with pytest.raises(ProgrammingError, match="permission denied"):
        db.execute(
            text(
                "INSERT INTO audit_log (occurred_at, actor_type, actor_name, action) "
                "VALUES ('2020-01-01', 'USER', 'x', 'x')"
            )
        )
