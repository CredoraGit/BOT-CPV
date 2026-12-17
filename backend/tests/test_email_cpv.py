"""Sending the Email CPV (plan, section 2.9). The customer's answer is phase 2."""

import logging

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from app.integrations import email_cpv
from app.models import ApiCall, Case, EmailApi, EmailAttempt, Process, Role
from app.services import config
from app.workflow import engine
from mocks import main as mocks
from tests.helpers import add_user
from tests.world import log_of

REQUEST = """POST {server}/powerautomate/workflows/test/triggers/manual/paths/invoke?api-version=1&sig={{{{secret:SIG}}}}
Content-Type: application/json
x-api-key: {{{{secret:KEY}}}}

{{"customerEmail": "{{{{Email}}}}", "customerName": "{{{{Name}}}}", "cardName": "{{{{Card}}}}", "caseId": "{{{{case_id}}}}"}}"""  # noqa: E501


@pytest.fixture
def mail(world, db, configure, vendor_address):
    """The world's process can send emails. Customers ending in 01 are on DNC, so they get one."""
    configure(
        email_api_hosts=vendor_address,
        email_api_secrets=SecretStr(f"SIG={mocks.EMAIL_SIG};KEY={mocks.EMAIL_KEY}"),
        email_api_timeout_seconds=1.5,
    )
    world.process.email_api = EmailApi(
        name="Email", raw_request=REQUEST.format(server=vendor_address)
    )
    db.commit()
    return configure


def states(db):
    db.rollback()
    return list(db.scalars(select(EmailAttempt.state).order_by(EmailAttempt.requested_at)))


def test_customer_on_dnc_gets_one_email(world, mail, db):
    case_id = world.add("01")
    world.work()
    case = world.case(case_id)
    assert (case.status, case.next_action_at) == ("EMAIL_CPV_SENT", None)
    [sent] = log_of("email")
    assert sent["request"] == {
        "customerEmail": "omar@example.com",
        "customerName": "Omar Example",
        "cardName": "Platinum",
        "caseId": case.number,
    }
    assert (states(db), log_of("bot_call")) == (["SENT"], [])
    # No reminder, and no time limit while answers are not received (phase 2).
    world.clock.move(days=30)
    engine.wake(db)
    db.commit()
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_SENT"
    assert len(log_of("email")) == 1


def test_email_is_sent_outside_calling_hours(world, mail):
    world.clock.move(hours=10)
    case_id = world.add("01")
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_SENT"


@pytest.mark.parametrize("email", ["", None, "nonsense"])
def test_case_without_a_usable_address_goes_to_manual_review(world, mail, email):
    case_id = world.add("01", email=email)
    world.work()
    case = world.case(case_id)
    assert (case.status, case.review_reason) == ("MANUAL_REVIEW", "NO_EMAIL")
    assert log_of("email") == []


@pytest.mark.parametrize(
    ("word", "reason", "state"),
    [
        ("error", "EMAIL_UNCERTAIN", "UNCERTAIN"),
        ("timeout", "EMAIL_UNCERTAIN", "UNCERTAIN"),
        ("refused", "EMAIL_REFUSED", "NOT_SENT"),
    ],
)
def test_problem_while_sending_is_never_repeated(world, mail, db, word, reason, state):
    case_id = world.add("01", email=f"{word}@example.com")
    world.work()
    world.clock.move(days=1)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", reason)
    assert states(db) == [state]
    assert len(log_of("email")) <= 1


def test_unreachable_server_means_no_email(world, mail, db):
    mail(email_api_hosts="http://127.0.0.1:1")
    world.process.email_api.raw_request = REQUEST.format(server="http://127.0.0.1:1")
    db.commit()
    case_id = world.add("01")
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "EMAIL_NOT_REACHED")
    assert states(db) == ["NOT_SENT"]


def test_restart_while_sending_never_causes_a_second_email(world, mail, db, monkeypatch):
    real = email_cpv.send_request

    def crash_after_sending(*details):
        real(*details)
        raise KeyboardInterrupt

    case_id = world.add("01")
    with monkeypatch.context() as broken:
        broken.setattr(engine.email_cpv, "send_request", crash_after_sending)
        with pytest.raises(KeyboardInterrupt):
            world.work()
    # Saving the process in the meantime must not wake a case that is being sent.
    engine.wake(db, world.process.id)
    engine.wake(db)
    db.commit()
    world.work()
    assert (world.status(case_id)[0], states(db)) == ("EMAIL_CPV_QUEUED", ["SENDING"])
    world.clock.move(minutes=6)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "EMAIL_UNCERTAIN")
    assert len(log_of("email")) == 1


def test_emails_wait_until_the_api_is_set_up(world, mail, db):
    admin = add_user(db, "admin@example.com", Role.ADMIN)
    raw = world.process.email_api.raw_request
    db.delete(world.process.email_api)
    db.commit()
    db.expire_all()
    case_id = world.add("01")
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert world.case(case_id).next_action_at is None
    assert "no Email CPV API" in engine.missing_email_settings(world.process, world.master)

    process = db.get(Process, world.process.id)
    names = ("name", "description", "dnc_enabled", "retry_count", "retry_gap_minutes")
    names += ("calling_days", "calling_from", "calling_to", "bot_process_id")
    data = config.ProcessData(
        **{name: getattr(process, name) for name in names},
        email_api=config.EmailApiData("Email", "", raw),
    )
    config.save_process(db, admin, process.id, data, None)
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_SENT"


@pytest.mark.parametrize(
    "missing", [{"email_api_hosts": ""}, {"email_api_secrets": SecretStr("KEY=x")}]
)
def test_emails_wait_for_env_settings(world, mail, missing):
    mail(**missing)
    case_id = world.add("01")
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert ".env" in engine.missing_email_settings(world.process, world.master)


def test_email_after_the_last_call(world, mail, db):
    world.process.retry_count = 0
    db.commit()
    case_id = world.add("12")
    world.work()
    case = world.case(case_id)
    # Stands in for a "no answer" result, which test_results.py covers.
    case.status = "EMAIL_CPV_QUEUED"
    case.next_action_at = case.inserted_at
    db.commit()
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_SENT"


def test_no_key_or_customer_data_is_logged_or_readable(world, mail, db, caplog):
    caplog.set_level(logging.INFO)
    case_id = world.add("01")
    world.work()
    entry = db.scalar(select(ApiCall).where(ApiCall.api == "EMAIL_CPV"))
    assert (entry.http_status, entry.case_id) == (202, case_id)
    assert entry.endpoint.endswith("/paths/invoke")
    everything = entry.endpoint + entry.request + entry.response + caplog.text
    private = [mocks.EMAIL_SIG, "mock%2Fsig", mocks.EMAIL_KEY, "omar@example.com", "Omar"]
    assert [word for word in private if word in everything] == []
    row = db.execute(text("SELECT row_to_json(email_attempts)::text FROM email_attempts")).scalar()
    assert "omar" not in row
    db.delete(db.get(Case, case_id))
    db.commit()
    assert states(db) == []
