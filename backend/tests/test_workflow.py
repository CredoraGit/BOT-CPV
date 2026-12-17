"""The rules that must never be broken (plan, section 2.1): tested with the practice services."""

import json
import threading
import time as clock_time
from datetime import UTC, datetime, time, timedelta

import pytest
import uvicorn
from pydantic import SecretStr, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.settings import Settings, get_settings
from app.integrations import bot, dnc
from app.models import (
    ApiCall,
    BotCallAttempt,
    Case,
    CpvMaster,
    CpvMasterField,
    DncCheck,
    Process,
    Role,
    Scope,
)
from app.services import cases, config
from app.services.api_clients import create_client, find_client
from app.services.audit import SERVER_COMMAND
from app.worker import main as worker
from app.workflow import engine
from app.workflow.calling_hours import next_opening
from mocks import main as mocks
from tests.helpers import add_user

# A Wednesday, 12:00 in Dubai.
NOON = datetime(2030, 1, 2, 8, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def vendor_address():
    """The practice services as a real web server."""
    server = uvicorn.Server(uvicorn.Config(mocks.app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        clock_time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def configure(monkeypatch, vendor_address):
    values = {
        "dnc_token_url": f"{vendor_address}/etisalat/serviceapis/confidential/oauth2/token",
        "dnc_check_url": f"{vendor_address}/etisalat/serviceapis/dncr/v0/check",
        "dnc_client_id": mocks.DNC_CLIENT_ID,
        "dnc_client_secret": SecretStr(mocks.DNC_CLIENT_SECRET),
        "dnc_timeout_seconds": 0.5,
        "bot_api_url": f"{vendor_address}/crm/Commonapi/BulkSend",
        "bot_api_key": SecretStr(mocks.BOT_KEY),
        "bot_agency_name": "credora financing brokers llc",
        "bot_timeout_seconds": 0.5,
    }

    def change(**new):
        values.update(new)
        settings = get_settings().model_copy(update=values)
        for module in (engine, dnc, bot):
            monkeypatch.setattr(module, "get_settings", lambda: settings)

    change()
    return change


@pytest.fixture
def world(db, configure, moving_clock, monkeypatch):
    """A process that may call now, and helpers to send cases through it."""
    moving_clock.ahead = NOON - datetime.now(UTC)
    mocks.reset()
    monkeypatch.setattr(mocks, "settings", mocks.Settings(timeout_seconds=0.8))
    dnc.tokens.token = ""
    return World(db, moving_clock)


class World:
    def __init__(self, db, clock):
        self.db, self.clock, self.count = db, clock, 0
        self.process, self.master = self.add_process("ENBD")
        key = create_client(db, SERVER_COMMAND, "Power Automate", Scope.CASES)
        self.client = find_client(db, key, Scope.CASES)

    def add_process(self, name, **values):
        defaults = {
            "calling_days": [1, 2, 3, 4, 5, 6],
            "calling_from": time(9),
            "calling_to": time(18),
            "bot_process_id": 39,
        }
        process = Process(name=name, **(defaults | values))
        self.db.add(process)
        self.db.flush()
        master = CpvMaster(
            process_id=process.id,
            name=f"{name} Cards",
            bot_campaign_id=42,
            bot_file_name=" sample (5).csv",
            bot_card_name_field="Card",
            bot_agent_code_field="Agent",
        )
        types = {"Name": "CUSTOMER_NAME", "Mobile": "MOBILE", "Card": "TEXT", "Agent": "TEXT"}
        master.all_fields = [
            CpvMasterField(name=field, field_type=type_, is_masked=False, sort_order=order)
            for order, (field, type_) in enumerate(types.items())
        ]
        self.db.add(master)
        self.db.commit()
        return process, master

    def add(self, ending="10", process="ENBD"):
        self.count += 1
        data = {
            "process": process,
            "cpv_master": f"{process} Cards",
            "submission_id": str(self.count),
            "Name": "Omar Example",
            "Mobile": f"05000000{ending}",
            "Card": "Platinum",
            "Agent": "A-7",
        }
        case = cases.receive(self.db, self.client, data, None).case
        self.db.commit()
        return case.id

    def work(self, limit=200):
        """Does everything that is due now."""
        for _ in range(limit):
            if not worker.work_once():
                return
        raise AssertionError("The workers never come to rest")

    def case(self, case_id):
        self.db.rollback()
        return self.db.scalar(
            select(Case).where(Case.id == case_id).execution_options(populate_existing=True)
        )

    def status(self, case_id):
        case = self.case(case_id)
        return case.status, case.failure_reason

    def attempts(self, case_id):
        self.db.rollback()
        query = select(BotCallAttempt.state).where(BotCallAttempt.case_id == case_id)
        return list(self.db.scalars(query.order_by(BotCallAttempt.id)))


def log_of(kind):
    return [entry for entry in mocks.memory.log if entry["kind"] == kind]


def test_case_goes_from_received_to_a_bot_call(world, db):
    case_id = world.add()
    world.work()
    case = world.case(case_id)
    assert [e.to_status for e in case.events] == [
        "RECEIVED",
        "DNC_CHECK",
        "BOT_CALL_QUEUED",
        "BOT_CALL_IN_PROGRESS",
    ]
    assert (case.dnc_status, world.attempts(case_id)) == ("NOT_LISTED", ["WAITING"])
    [call] = log_of("bot_call")
    assert call["request"] == {
        "data": [
            {
                "customer_number": "500000010",
                "customer_name": "Omar Example",
                "card_name": "Platinum",
                "sales_agent_name": "",
                "agency_name": "credora financing brokers llc",
                "agent_code": "A-7",
                "dialed": "0",
            }
        ],
        "process_id": 39,
        "campaign_id": 42,
        "file_name": " sample (5).csv",
        "retain_previous_agnt_mapping": "true",
    }
    assert db.scalar(select(BotCallAttempt.vendor_record_id)) == call["record_id"]


# --- DNC -------------------------------------------------------------------------------------


def test_listed_customer_is_never_called(world):
    case_id = world.add("01")
    world.work()
    assert (world.status(case_id)[0], world.case(case_id).dnc_status) == (
        "EMAIL_CPV_QUEUED",
        "LISTED",
    )
    assert log_of("bot_call") == []


def test_number_unknown_to_the_operator_is_called_and_recorded(world):
    case_id = world.add("02")
    world.work()
    assert world.case(case_id).dnc_status == "NO_DATA"
    assert len(log_of("bot_call")) == 1


@pytest.mark.parametrize(
    ("ending", "reason"),
    [
        ("03", "DNC_UNCLEAR"),
        ("04", "DNC_ERROR"),
        ("05", "DNC_NO_ANSWER"),
        ("06", "DNC_ERROR"),
        ("07", "DNC_UNCLEAR"),
    ],
)
def test_unclear_dnc_answer_never_leads_to_a_call(world, ending, reason):
    case_id = world.add(ending)
    for _ in range(3):
        world.work()
        assert world.status(case_id) == ("DNC_CHECK", None)
        world.clock.move(minutes=5, seconds=1)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", reason)
    assert log_of("bot_call") == []


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        {},
        {"ackMessage": {"status": "SUCCESS"}, "details": []},
        {"ackMessage": None, "details": None},
        {
            "ackMessage": {"status": "SUCCESS"},
            "details": [{"accountNumber": "0500000099", "dncrStatus": "FALSE"}],
        },
        {
            "ackMessage": {"status": "SUCCESS"},
            "details": [{"accountNumber": "0500000010", "dncrStatus": False}],
        },
        {
            "ackMessage": {"status": "SUCCESS"},
            "details": [{"accountNumber": "0500000010", "dncrStatus": None}],
        },
        {
            "ackMessage": {"status": "SUCCESS"},
            "details": [{"accountNumber": "0500000010", "dncrStatus": "false"}],
        },
    ],
)
def test_only_known_dnc_answers_count(answer):
    assert dnc._read(answer, "0500000010") is None


def test_ended_token_is_replaced_once(world):
    dnc.tokens.token, dnc.tokens.ends = "old", clock_time.monotonic() + 100
    case_id = world.add()
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    world.add("11")
    world.work()
    assert len(log_of("dnc_token")) == 1


def test_old_dnc_answer_is_checked_again_before_the_call(world):
    world.clock.ahead += timedelta(hours=8)
    case_id = world.add("08")
    world.work()
    assert (world.status(case_id)[0], world.case(case_id).dnc_status) == (
        "BOT_CALL_QUEUED",
        "NOT_LISTED",
    )
    # The customer joins the DNC list overnight.
    world.clock.move(hours=14)
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert (len(log_of("dnc_check")), log_of("bot_call")) == (2, [])


def test_dnc_check_can_be_switched_off(world, db):
    world.process.dnc_enabled = False
    db.commit()
    case_id = world.add("01")
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    assert log_of("dnc_check") == []


# --- Calling hours ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "opens"),
    [
        ("2030-01-02T05:00", "2030-01-02T05:00"),
        ("2030-01-02T13:59", "2030-01-02T13:59"),
        ("2030-01-02T14:00", "2030-01-03T05:00"),
        ("2030-01-02T04:59", "2030-01-02T05:00"),
        # Saturday evening: Sunday is closed, so Monday.
        ("2030-01-05T14:00", "2030-01-07T05:00"),
        # 23:00 UTC is already the next day in Dubai.
        ("2030-01-01T23:00", "2030-01-02T05:00"),
    ],
)
def test_next_opening(now, opens):
    process = Process(calling_days=[1, 2, 3, 4, 5, 6], calling_from=time(9), calling_to=time(18))
    moment = datetime.fromisoformat(now).replace(tzinfo=UTC)
    assert next_opening(process, moment) == datetime.fromisoformat(opens).replace(tzinfo=UTC)
    process.calling_days = [moment.isoweekday()]
    assert next_opening(process, moment) is not None
    process.calling_days = []
    assert next_opening(process, moment) is None


def test_no_call_outside_calling_hours(world):
    world.clock.ahead += timedelta(hours=6)
    case_id = world.add()
    world.work()
    world.clock.move(hours=14, minutes=59)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_QUEUED"
    assert log_of("bot_call") == []
    world.clock.move(minutes=2)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


# --- Settings --------------------------------------------------------------------------------


def test_calls_wait_for_bot_settings_and_start_when_saved(world, db):
    admin = add_user(db, "admin@example.com", Role.ADMIN)
    world.master.bot_file_name = None
    db.commit()
    case_id = world.add()
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_QUEUED"
    assert world.case(case_id).next_action_at is None

    fields = [
        config.FieldData(f.name, config.FieldType(f.field_type), f.is_masked)
        for f in world.master.fields
    ]
    data = config.MasterData(
        world.process.id, "ENBD Cards", "", fields, bot_campaign_id=42, bot_file_name="new.csv"
    )
    config.save_master(db, admin, world.master.id, data, None)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


@pytest.mark.parametrize(
    "missing",
    [
        {"bot_api_key": SecretStr("")},
        {"bot_api_url": ""},
        {"dnc_client_secret": SecretStr("")},
    ],
)
def test_nothing_is_contacted_without_env_settings(world, configure, db, missing):
    configure(**missing)
    case_id = world.add()
    world.work()
    assert world.case(case_id).next_action_at is None
    assert log_of("bot_call") == []
    assert engine.missing_settings(world.process, world.master)
    # The worker looks again when it is restarted with the right settings.
    configure(
        bot_api_key=SecretStr(mocks.BOT_KEY),
        dnc_client_secret=SecretStr(mocks.DNC_CLIENT_SECRET),
        bot_api_url=dnc.get_settings().dnc_check_url.replace(
            "/etisalat/serviceapis/dncr/v0/check", "/crm/Commonapi/BulkSend"
        ),
    )
    engine.wake(db)
    db.commit()
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


def test_vendor_addresses_need_https_in_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("BOT_API_URL", "http://vendor/")
    with pytest.raises(ValidationError, match="https"):
        Settings()


# --- Limits ----------------------------------------------------------------------------------


def test_no_call_beyond_the_limit(world, db):
    case_id = world.add()
    case = world.case(case_id)
    case.mobile_fingerprint = "x"
    for number in range(1, 4):
        db.add(
            BotCallAttempt(
                case_id=case_id,
                process_id=world.process.id,
                round_no=1,
                attempt_no=number,
                mobile_fingerprint="x",
                state="NO_RESULT",
                requested_at=NOON - timedelta(days=1),
            )
        )
    db.commit()
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert log_of("bot_call") == []


def test_only_one_open_call_per_number(world):
    world.add_process("RAK")
    first, second = world.add(), world.add(process="RAK")
    world.work()
    states = [world.status(case_id)[0] for case_id in (first, second)]
    assert states == ["BOT_CALL_IN_PROGRESS", "BOT_CALL_QUEUED"]
    # After 60 minutes without a result, the number is free again.
    world.clock.move(minutes=61)
    world.work()
    world.clock.move(seconds=16)
    world.work()
    assert world.status(first) == ("TECH_ERROR", "BOT_NO_RESULT")
    assert world.attempts(first) == ["NO_RESULT"]
    assert world.status(second)[0] == "BOT_CALL_IN_PROGRESS"


def test_database_refuses_two_open_calls_to_one_number(world, db):
    case_id = world.add()
    world.work()
    db.rollback()
    open_call = db.scalar(select(BotCallAttempt))
    db.add(
        BotCallAttempt(
            case_id=case_id,
            process_id=world.process.id,
            round_no=1,
            attempt_no=2,
            mobile_fingerprint=open_call.mobile_fingerprint,
            state="WAITING",
            requested_at=NOON,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


def test_slots_per_process(world, configure):
    configure(max_calls_per_process=2)
    world.add_process("RAK")
    ids = [world.add(str(number)) for number in range(30, 35)]
    other = world.add("40", process="RAK")
    world.work()
    states = [world.status(case_id)[0] for case_id in ids]
    assert states.count("BOT_CALL_IN_PROGRESS") == 2
    assert world.status(other)[0] == "BOT_CALL_IN_PROGRESS"


def test_rules_hold_with_many_workers_at_once(world, configure):
    """40 cases, 20 numbers, 5 slots, 8 workers: never too many calls, never a number twice."""
    configure(max_calls_per_process=5)
    ids = [world.add(str(30 + number % 20)) for number in range(40)]
    stop = threading.Event()
    threads = [threading.Thread(target=worker.work, args=(stop,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    deadline = clock_time.monotonic() + 30
    while len(log_of("bot_call")) < 5 and clock_time.monotonic() < deadline:
        clock_time.sleep(0.05)
    clock_time.sleep(2)
    stop.set()
    for thread in threads:
        thread.join()
    numbers = [call["request"]["data"][0]["customer_number"] for call in log_of("bot_call")]
    assert (len(numbers), len(set(numbers))) == (5, 5)
    states = [world.status(case_id)[0] for case_id in ids]
    assert states.count("BOT_CALL_IN_PROGRESS") == 5
    assert "TECH_ERROR" not in states


# --- Never call twice by accident ------------------------------------------------------------


@pytest.mark.parametrize(
    ("ending", "reason", "state"),
    [
        ("18", "BOT_UNCERTAIN", "UNCERTAIN"),
        ("19", "BOT_UNCERTAIN", "UNCERTAIN"),
        ("20", "BOT_UNCERTAIN", "UNCERTAIN"),
        ("22", "BOT_REFUSED", "NOT_PLACED"),
    ],
)
def test_problem_while_calling_is_never_repeated(world, ending, reason, state):
    case_id = world.add(ending)
    world.work()
    world.clock.move(hours=2)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", reason)
    assert world.attempts(case_id) == [state]
    assert len(log_of("bot_call")) <= 1


def test_wrong_key_and_unreachable_server_mean_no_call(world, configure):
    configure(bot_api_key=SecretStr("wrong"))
    refused = world.add()
    world.work()
    assert world.status(refused) == ("TECH_ERROR", "BOT_REFUSED")
    configure(bot_api_url="http://127.0.0.1:1/")
    unreachable = world.add()
    world.work()
    assert world.status(unreachable) == ("TECH_ERROR", "BOT_NOT_REACHED")
    assert world.attempts(unreachable) == ["NOT_PLACED"]


def test_uncertain_call_blocks_the_number_for_a_while(world):
    world.add("19")
    second = world.add("19")
    world.work()
    assert world.status(second)[0] == "BOT_CALL_QUEUED"
    assert len(log_of("bot_call")) == 1


def test_restart_during_a_call_request_never_causes_a_second_call(world, monkeypatch):
    real = bot.start_call

    def crash_after_sending(call):
        real(call)
        raise KeyboardInterrupt

    case_id = world.add()
    monkeypatch.setattr(engine.bot, "start_call", crash_after_sending)
    with pytest.raises(KeyboardInterrupt):
        world.work()
    monkeypatch.setattr(engine.bot, "start_call", real)
    assert world.attempts(case_id) == ["REQUESTING"]
    world.work()
    world.clock.move(minutes=6)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "BOT_UNCERTAIN")
    assert world.attempts(case_id) == ["UNCERTAIN"]
    assert len(log_of("bot_call")) == 1


def test_restart_during_a_dnc_check_is_repaired(world, monkeypatch, caplog):
    def crash(mobile):
        raise RuntimeError(f"secret {mobile}")

    case_id = world.add()
    with monkeypatch.context() as broken:
        broken.setattr(engine.dnc, "check", crash)
        world.work()
    assert world.status(case_id)[0] == "DNC_CHECK"
    assert "RuntimeError" in caplog.text
    assert "500000010" not in caplog.text
    world.clock.move(minutes=6)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


# --- Log -------------------------------------------------------------------------------------


def test_calls_to_vendors_are_logged_without_keys_or_customer_data(world, db):
    case_id = world.add()
    world.work()
    db.rollback()
    calls = list(db.scalars(select(ApiCall).order_by(ApiCall.id)))
    assert [c.api for c in calls] == ["DNC_TOKEN", "DNC_CHECK", "BOT_CALL"]
    assert all((c.http_status, c.case_id) == (200, case_id) for c in calls)
    everything = "".join(c.request + c.response for c in calls)
    for private in (
        "500000010",
        "Omar",
        "Platinum",
        mocks.BOT_KEY,
        mocks.DNC_CLIENT_SECRET,
        dnc.tokens.token,
    ):
        assert private not in everything
    assert '"process_id": 39' in calls[2].request
    assert json.loads(calls[1].response)["details"][0]["dncrStatus"] == "FALSE"


def test_number_is_not_readable_in_the_new_tables(world, db):
    world.add()
    world.work()
    db.rollback()
    assert db.scalar(select(func.count(DncCheck.id))) == 1
    for table in ("dnc_checks", "bot_call_attempts", "cases", "case_events"):
        rows = db.execute(text(f"SELECT row_to_json({table})::text FROM {table}")).scalars()  # noqa: S608
        assert all("500000010" not in row for row in rows)
