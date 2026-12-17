"""Customer data is deleted after 90 days; totals and the audit log stay (plan, section 5)."""

import pytest
from sqlalchemy import delete, func, select, text

from app.core import clock
from app.core.heartbeat import BACKUP
from app.models import (
    Alert,
    ApiCall,
    AuditEntry,
    Case,
    DailyStat,
    EmailAttempt,
    Role,
    ServiceHeartbeat,
)
from app.services import alerts, retention
from tests.helpers import add_user, sign_in
from tests.test_case_screens import FAILED, fix
from tests.test_dashboard import put
from tests.test_email_cpv import mail as mail  # noqa: PLC0414
from tests.test_results import called
from tests.test_results import vendor as vendor  # noqa: PLC0414
from tests.test_tech_errors import mailbox as mailbox  # noqa: PLC0414
from tests.test_tech_errors import mails as mails  # noqa: PLC0414

# Everything else that belongs to a case must be empty when no cases are left.
STAY = {
    "alembic_version",
    "alerts",
    "api_clients",
    "audit_log",
    "cpv_master_fields",
    "cpv_masters",
    "daily_stats",
    "process_apis",
    "processes",
    "service_heartbeats",
    "user_process_access",
    "user_sessions",
    "users",
}


def rows(db):
    names = db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).all()
    return {name: db.scalar(text(f'SELECT count(*) FROM "{name}"')) for name in names}  # noqa: S608


def attention(client, kind):
    items = client.get("/api/app/dashboard", params={"range": "today"}).json()["attention"]
    return next((item for item in items if item["kind"] == kind), None)


@pytest.fixture
def admin(client, db, world):
    sign_in(client, add_user(db, "admin@example.com", Role.ADMIN))
    return client


def test_everything_of_old_cases_is_deleted(world, vendor, mail, admin, db):
    """One case with every kind of data: calls, transcript, edits, a comment and an email."""
    audited = db.scalar(select(func.count()).select_from(AuditEntry))
    case_id = called(world)
    vendor(case_id, **(FAILED | {"failure_reason": "Wrong date", "transcript": "Bot: Hello"}))
    assert fix(admin, case_id, Agent="A-8").status_code == 204
    emailed = world.add("01")
    world.work()
    assert world.status(emailed)[0] == "EMAIL_CPV_SENT"
    before = rows(db)
    assert all(before[name] for name in before.keys() - STAY), before

    # 2 January plus 90 days: the last moment, and the first moment after it.
    world.clock.move(days=90)
    db.rollback()
    assert retention.save_and_delete(db) == 0
    assert db.scalar(select(func.count()).select_from(Case)) == 2
    world.clock.move(days=1)
    assert retention.save_and_delete(db) == 2
    db.commit()
    left = rows(db)
    assert {name: left[name] for name in left.keys() - STAY if left[name]} == {}
    assert db.scalar(select(func.sum(DailyStat.cases))) == 2

    assert left["audit_log"] > audited
    entry = db.scalars(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).one()
    assert (entry.action, entry.actor_name) == ("CASES_DELETED", "System")
    assert entry.details == {"row_count": 2, "received_before": "2030-01-03"}


def test_open_cases_are_deleted_too_and_calls_without_a_case(world, db):
    old = put(world, "MANUAL_REVIEW", days_ago=91)
    new = put(world, "MANUAL_REVIEW", days_ago=90)
    for days in (91, 90):
        db.add(
            ApiCall(
                occurred_at=clock.now() - retention.timedelta(days=days),
                api="DNC_TOKEN",
                endpoint="x",
                duration_ms=1,
                request="",
                response="",
            )
        )
    db.commit()
    nightly = retention.Nightly()
    nightly.check(db)
    assert (world.case(old), world.case(new).id) == (None, new)
    query = select(func.count()).select_from(ApiCall).where(ApiCall.api == "DNC_TOKEN")
    assert db.scalar(query) == 1


def test_nothing_is_deleted_when_the_totals_cannot_be_saved(world, db, monkeypatch):
    case_id = put(world, days_ago=100)

    def fail(_):
        raise RuntimeError

    monkeypatch.setattr(retention.daily_stats, "save", fail)
    nightly = retention.Nightly()
    with pytest.raises(RuntimeError):
        nightly.check(db)
    assert world.case(case_id) is not None
    # And it is tried again.
    assert nightly.done_on is None


def test_open_cases_are_announced_before_they_are_deleted(world, admin, db):
    open_case = put(world, "MANUAL_REVIEW", days_ago=81)
    put(world, "MANUAL_REVIEW", days_ago=80)
    put(world, "CPV_SUCCESS", days_ago=85)
    put(world, "EMAIL_CPV_SENT", days_ago=85)
    item = attention(admin, "expiring")
    assert (item["count"], item["master_id"]) == (1, world.master.id)
    assert item["text"] == "Still open after 80 days · deleted after 90"
    reply = admin.post(
        "/api/app/cases/search", json={"master_id": world.master.id, "filter": "expiring"}
    )
    assert [row["id"] for row in reply.json()["cases"]] == [open_case]


# --- Late backups ----------------------------------------------------------------------------


def backup_made(db, **ago):
    db.execute(delete(ServiceHeartbeat))
    db.add(ServiceHeartbeat(service=BACKUP, last_seen_at=clock.now() - retention.timedelta(**ago)))
    db.commit()


@pytest.mark.real_backup_check
def test_a_missing_backup_is_shown_to_admins_and_mailed(world, admin, mails, db):
    def check():
        db.rollback()
        alerts.check(db)
        return len(mails)

    backup_made(db, hours=25)
    assert attention(admin, "backup") is None
    assert check() == 0
    backup_made(db, hours=50)
    assert attention(admin, "backup")["count"] == 2
    assert check() == 0
    world.clock.move(minutes=3)
    assert check() == 1
    assert "The last good backup: 31 Dec 2029 10:00." in mails[0]
    # One email, until it works again.
    world.clock.move(minutes=10)
    assert check() == 1
    backup_made(db, hours=0)
    assert check() == 1
    db.rollback()
    assert db.scalar(select(Alert.resolved_at).where(Alert.api == "BACKUP"))


@pytest.mark.real_backup_check
def test_users_do_not_see_the_backup(world, client, db):
    sign_in(client, add_user(db, access=[(world.process, False)]))
    assert attention(client, "backup") is None


def test_email_attempts_are_part_of_the_case():
    """Every table with customer data is deleted with the case by the database itself."""
    [link] = EmailAttempt.__table__.c.case_id.foreign_keys
    assert link.ondelete == "CASCADE"
