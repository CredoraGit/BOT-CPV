"""A process that may call, the practice services, and helpers to send cases through."""

import threading
import time as clock_time
from datetime import UTC, datetime, time

import pytest
import uvicorn
from pydantic import SecretStr
from sqlalchemy import select

from app.core.settings import get_settings
from app.integrations import bot, dnc, email_cpv
from app.models import BotCallAttempt, Case, CpvMaster, CpvMasterField, Process, Scope
from app.services import cases, email_request
from app.services.api_clients import create_client, find_client
from app.services.audit import SERVER_COMMAND
from app.worker import main as worker
from app.workflow import engine, results
from mocks import main as mocks

# A Wednesday, 12:00 in Dubai.
NOON = datetime(2030, 1, 2, 8, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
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
        "dnc_timeout_seconds": 1.5,
        "bot_api_url": f"{vendor_address}/crm/Commonapi/BulkSend",
        "bot_api_key": SecretStr(mocks.BOT_KEY),
        "bot_agency_name": "credora financing brokers llc",
        "bot_timeout_seconds": 1.5,
    }

    def change(**new):
        values.update(new)
        settings = get_settings().model_copy(update=values)
        for module in (engine, dnc, bot, results, email_request, email_cpv):
            monkeypatch.setattr(module, "get_settings", lambda: settings)

    change()
    return change


@pytest.fixture
def world(db, configure, moving_clock, monkeypatch):
    """A process that may call now, and helpers to send cases through it."""
    moving_clock.ahead = NOON - datetime.now(UTC)
    mocks.reset()
    monkeypatch.setattr(mocks, "settings", mocks.Settings(timeout_seconds=2))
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
        types["Email"] = "EMAIL"
        master.all_fields = [
            CpvMasterField(name=field, field_type=type_, is_masked=False, sort_order=order)
            for order, (field, type_) in enumerate(types.items())
        ]
        self.db.add(master)
        self.db.commit()
        return process, master

    def add(self, ending="10", process="ENBD", email="omar@example.com", **extra):
        self.count += 1
        data = {
            "process": process,
            "cpv_master": f"{process} Cards",
            "submission_id": str(self.count),
            "Name": "Omar Example",
            "Mobile": f"05000000{ending}",
            "Card": "Platinum",
            "Agent": "A-7",
            # An empty value arrives as an empty text.
            "Email": email or "",
            **extra,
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
