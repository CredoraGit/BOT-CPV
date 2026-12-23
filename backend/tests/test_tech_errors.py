"""Restarting tech errors, and one alert per outage (plan, sections 2.3 and 2.5, D10)."""

import socketserver
import threading

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select

from app import manage
from app.core.settings import Settings, get_settings
from app.models import Alert, AuditEntry, BotCallAttempt, Case, EmailApi, EmailAttempt, Role
from app.services import alerts
from app.workflow import recovery
from app.workflow.recovery import FailedApi
from mocks import main as mocks
from tests.helpers import add_user, sign_in
from tests.test_email_cpv import REQUEST
from tests.world import log_of

URL = "/api/app/tech-errors"


@pytest.fixture
def admin(db, world):
    return add_user(db, "admin@example.com", Role.ADMIN)


def stop(world, ending="04", **values):
    """A case that is a tech error: by default its DNC check failed."""
    case_id = world.add(ending, **values)
    for _ in range(4):
        world.work()
        if world.status(case_id)[0] == "TECH_ERROR":
            return case_id
        world.clock.move(minutes=5, seconds=1)
    raise AssertionError(world.status(case_id))


def repair(monkeypatch, *numbers):
    """The practice services now answer normally for these numbers."""
    normal = mocks.scenarios.NUMBERS["10"]
    for number in numbers:
        monkeypatch.setitem(mocks.scenarios.NUMBERS, number, normal)


def restart(world, db, admin, case_id):
    db.rollback()
    recovery.restart_case(db, admin, case_id, None)
    world.work()
    return world.status(case_id)


# --- Restarting ------------------------------------------------------------------------------


def test_case_recovers_after_an_outage(world, db, admin, monkeypatch):
    case_id = stop(world)
    repair(monkeypatch, "04")
    assert restart(world, db, admin, case_id) == ("BOT_CALL_IN_PROGRESS", None)
    event = next(e for e in world.case(case_id).events if e.reason == "REINITIATED")
    assert (event.from_status, event.to_status) == ("TECH_ERROR", "DNC_CHECK")
    assert event.triggered_by == admin.full_name
    entry = db.scalar(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1))
    assert (entry.entity_id, entry.actor_name) == (f"CPV-{case_id}", admin.full_name)


def test_restart_while_the_problem_continues_becomes_a_tech_error_again(world, db, admin):
    case_id = stop(world)
    assert restart(world, db, admin, case_id)[0] == "DNC_CHECK"
    for _ in range(3):
        world.clock.move(minutes=5, seconds=1)
        world.work()
    assert world.status(case_id) == ("TECH_ERROR", "DNC_ERROR")


def test_refused_call_is_placed_again(world, db, admin, monkeypatch):
    case_id = stop(world, "22")
    repair(monkeypatch, "22")
    assert restart(world, db, admin, case_id)[0] == "BOT_CALL_IN_PROGRESS"
    assert world.attempts(case_id) == ["NOT_PLACED", "WAITING"]


def test_uncertain_call_counts_and_blocks_the_number_for_an_hour(world, db, admin, monkeypatch):
    case_id = stop(world, "18")
    repair(monkeypatch, "18")
    assert restart(world, db, admin, case_id)[0] == "BOT_CALL_QUEUED"
    world.clock.move(minutes=61)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    assert world.attempts(case_id) == ["UNCERTAIN", "WAITING"]


def test_restart_never_goes_beyond_the_call_limit(world, db, admin):
    """The limit is reached, so it continues with the email, also outside calling hours."""
    world.process.retry_count = 0
    db.commit()
    case_id = stop(world, "18")
    world.clock.move(hours=8)
    assert restart(world, db, admin, case_id)[0] == "EMAIL_CPV_QUEUED"
    assert world.attempts(case_id) == ["UNCERTAIN"]


def test_restarted_case_on_dnc_is_still_not_called(world, db, admin, monkeypatch):
    case_id = stop(world, "22")
    world.clock.move(minutes=20)
    monkeypatch.setitem(mocks.scenarios.NUMBERS, "22", mocks.scenarios.NUMBERS["01"])
    assert restart(world, db, admin, case_id)[0] == "EMAIL_CPV_QUEUED"
    assert log_of("bot_call") == []


def test_uncertain_email_is_sent_again_only_after_a_restart(
    world, db, admin, configure, vendor_address, monkeypatch
):
    configure(
        email_api_hosts=vendor_address,
        email_api_secrets=SecretStr(f"SIG={mocks.EMAIL_SIG};KEY={mocks.EMAIL_KEY}"),
    )
    raw = REQUEST.format(server=vendor_address)
    world.process.email_api = EmailApi(name="Email", raw_request=raw)
    db.commit()
    case_id = stop(world, "01", email="error@example.com")
    monkeypatch.delitem(mocks.scenarios.EMAILS, "error")
    assert restart(world, db, admin, case_id) == ("EMAIL_CPV_SENT", None)
    assert sorted(db.scalars(select(EmailAttempt.state))) == ["SENT", "UNCERTAIN"]


@pytest.mark.parametrize(
    ("outcome", "disposition", "expected"),
    [
        ("CONNECTED", "SUCCESS", "CPV_SUCCESS"),
        ("CONNECTED", "FAILED", "MANUAL_REVIEW"),
        ("NO_ANSWER", "NOT_SUCCESSFUL", "CPV_CALL_FAILED"),
        # Not understood, so the customer is called again.
        ("CONNECTED", None, "BOT_CALL_IN_PROGRESS"),
    ],
)
def test_late_result_is_used_instead_of_calling_again(
    world, db, admin, configure, outcome, disposition, expected
):
    configure(bot_no_answer_minutes=0)
    case_id = world.add()
    world.work()
    world.clock.move(minutes=61)
    world.work()
    attempt = db.scalar(select(BotCallAttempt))
    attempt.result_at = attempt.requested_at
    attempt.call_outcome, attempt.disposition = outcome, disposition
    db.commit()
    assert recovery.newest_cases(db)[0].result_arrived_late is (disposition is not None)
    assert restart(world, db, admin, case_id)[0] == expected
    assert len(log_of("bot_call")) == (1 if disposition else 2)


def test_restart_all_touches_only_the_chosen_process_and_step(world, db, admin, monkeypatch):
    monkeypatch.setattr(recovery, "BATCH", 2)
    world.add_process("RAK")
    dnc = [stop(world) for _ in range(5)]
    other_step, other_process = stop(world, "22"), stop(world, process="RAK")
    repair(monkeypatch, "04", "22")
    db.rollback()
    assert recovery.restart_all(db, admin, world.process.id, FailedApi.DNC, None) == 5
    assert recovery.restart_all(db, admin, world.process.id, FailedApi.DNC, None) == 0
    world.work()
    assert all(world.status(case_id)[0] != "TECH_ERROR" for case_id in dnc)
    assert world.status(other_step)[0] == world.status(other_process)[0] == "TECH_ERROR"


# --- Screen ----------------------------------------------------------------------------------


def test_admin_sees_and_restarts_tech_errors(world, db, admin, client):
    first, second = stop(world), stop(world, "18")
    sign_in(client, admin)
    page = client.get(URL).json()
    assert page["total"] == 2
    assert [(g["api"], g["count"], g["maybe_contacted"]) for g in page["groups"]] == [
        ("BOT", 1, 1),
        ("DNC", 1, 0),
    ]
    assert [(c["id"], c["maybe_contacted"]) for c in page["cases"]] == [
        (second, True),
        (first, False),
    ]
    assert page["cases"][1]["reason"] == "The DNC service answered with an error"
    assert "500000" not in str(page)
    assert "Omar" not in str(page)
    assert client.get("/api/app/cpv-masters").json()["tech_errors"] == 2

    body = {"process_id": world.process.id, "api": "DNC"}
    assert client.post(f"{URL}/restart", json=body).json() == {"restarted": 1}
    assert client.post(f"{URL}/cases/{second}/restart").json() == {"restarted": 1}
    again = client.post(f"{URL}/cases/{second}/restart")
    assert (again.status_code, "no longer" in again.json()["detail"]) == (400, True)
    assert client.get(URL).json()["total"] == 0
    assert client.post(f"{URL}/restart", json=body | {"api": "%"}).status_code == 422


def test_only_admins_may_see_or_restart_tech_errors(world, db, client):
    case_id = stop(world)
    assert client.get(URL).status_code == 401
    sign_in(client, add_user(db, "qa@example.com"))
    body = {"process_id": world.process.id, "api": "DNC"}
    assert client.get(URL).status_code == 403
    assert client.post(f"{URL}/restart", json=body).status_code == 403
    assert client.post(f"{URL}/cases/{case_id}/restart").status_code == 403
    assert world.status(case_id)[0] == "TECH_ERROR"


def test_every_reason_has_a_text():
    assert set(recovery.MAYBE_CONTACTED) <= set(recovery.REASONS)
    assert {reason.partition("_")[0] for reason in recovery.REASONS} == set(FailedApi)


# --- Alerts ----------------------------------------------------------------------------------


@pytest.fixture
def mailbox():
    """A small mail server that keeps what it receives."""
    mails = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"220 test\r\n")
            while line := self.rfile.readline():
                command = line[:4].upper()
                if command == b"DATA":
                    self.wfile.write(b"354 go\r\n")
                    mail = b""
                    while (part := self.rfile.readline()) != b".\r\n":
                        mail += part
                    mails.append(mail.decode())
                self.wfile.write(b"221 bye\r\n" if command == b"QUIT" else b"250 ok\r\n")
                if command == b"QUIT":
                    return

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    mails_and_port = (mails, server.server_address[1])
    yield mails_and_port
    server.shutdown()
    server.server_close()


@pytest.fixture
def mails(mailbox, monkeypatch):
    received, port = mailbox
    settings = get_settings().model_copy(
        update={
            "smtp_host": "127.0.0.1",
            "smtp_port": port,
            "smtp_security": "none",
            "smtp_from": "cpv@example.com",
            "alert_recipients": "it@example.com, lead@example.com",
        }
    )
    for module in (alerts, manage):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    return received


def check(world, db, **later):
    world.clock.move(**later)
    db.rollback()
    alerts.check(db)
    db.rollback()


def test_one_outage_sends_one_email(world, db, mails):
    world.add_process("RAK")
    numbers = [world.case(stop(world)).number, world.case(stop(world, process="RAK")).number]
    check(world, db, minutes=3)
    stop(world)
    for _ in range(10):
        check(world, db, minutes=5)
    assert len(mails) == 1
    [mail] = mails
    assert "DNC check: 2 cases have stopped" in mail
    assert all(number in mail for number in numbers)
    assert "- ENBD: The DNC service answered with an error (1)" in mail
    assert "it@example.com, lead@example.com" in mail
    assert "500000" not in mail
    assert "Omar" not in mail


def test_next_outage_sends_a_new_email(world, db, mails):
    stop(world)
    check(world, db, minutes=3)
    check(world, db, minutes=61)
    assert db.scalar(select(Alert.resolved_at)) is not None
    stop(world)
    check(world, db, minutes=3)
    assert len(mails) == 2
    assert db.scalar(select(func.count(Alert.id))) == 2


def test_the_email_waits_two_minutes_to_count_the_cases(world, db, mails):
    stop(world, "22")
    check(world, db)
    assert mails == []
    stop(world, "22")
    check(world, db, minutes=3)
    assert "2 cases have stopped" in mails[0]


def test_each_failed_step_has_its_own_alert(world, db, mails):
    stop(world)
    stop(world, "22")
    check(world, db, minutes=3)
    assert sorted("Bot call" in mail for mail in mails) == [False, True]


def test_outage_that_continues_sends_a_daily_reminder(world, db, mails, monkeypatch):
    monkeypatch.setattr(alerts, "REMIND", alerts.timedelta(minutes=30))
    stop(world)
    check(world, db, minutes=3)
    check(world, db, minutes=20)
    assert len(mails) == 1
    check(world, db, minutes=15)
    assert len(mails) == 2


def test_no_email_when_everything_was_restarted_in_time(world, db, mails, admin):
    case_id = stop(world, "22")
    db.rollback()
    recovery.restart_case(db, admin, case_id, None)
    check(world, db, minutes=3)
    assert mails == []


def test_mail_server_problem_is_tried_again(world, db, mails, monkeypatch, caplog):
    stop(world)
    with monkeypatch.context() as broken:
        broken.setattr(alerts, "send", lambda *_: (_ for _ in ()).throw(OSError("secret")))
        check(world, db, minutes=3)
    assert "OSError" in caplog.text
    assert "secret" not in caplog.text
    check(world, db, minutes=1)
    assert mails == []
    check(world, db, minutes=5)
    assert len(mails) == 1


def test_without_mail_settings_the_alert_is_kept(world, db):
    stop(world)
    check(world, db, minutes=3)
    assert db.scalar(select(Alert.sent_at)) is None
    assert db.scalar(select(Alert.tried_at)) is not None


def test_test_alert_command(db, mails, monkeypatch, capsys):
    assert manage.main(["test-alert"]) == 0
    assert "This is a test" in mails[0]
    monkeypatch.setattr(manage, "get_settings", get_settings)
    assert manage.main(["test-alert"]) == 1


def test_mail_settings_are_checked(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SMTP_SECURITY", "none")
    with pytest.raises(ValidationError, match="starttls"):
        Settings()
    monkeypatch.setenv("SMTP_SECURITY", "tls")
    monkeypatch.setenv("ALERT_RECIPIENTS", "nonsense")
    with pytest.raises(ValidationError, match="email addresses"):
        Settings()


def test_alerts_and_deleted_cases(world, db, mails):
    """Cases are deleted after 90 days; alerts must not depend on them."""
    db.delete(db.get(Case, stop(world)))
    db.commit()
    check(world, db, minutes=3)
    assert mails == []
