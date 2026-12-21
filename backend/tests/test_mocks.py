import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app.integrations import bot_result
from mocks import main as mocks
from mocks import scenarios

DNC = "/etisalat/serviceapis/dncr/v0/check"
TOKEN = "/etisalat/serviceapis/confidential/oauth2/token"
BOT = "/crm/Commonapi/BulkSend"


@pytest.fixture
def results(monkeypatch):
    """Stands in for our platform and collects the results the vendors send."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, self.headers["X-API-Key"], body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(
        mocks,
        "settings",
        mocks.Settings(f"{address}/bot", "bot", f"{address}/email", "email", 0.05, 0.6, 0.2),
    )
    yield received
    server.shutdown()
    server.server_close()


@pytest.fixture
def vendors(results):
    mocks.reset()
    yield TestClient(mocks.app)
    # Results that are still waiting are cancelled.
    mocks.reset()


def wait_for(results, count, seconds=5):
    deadline = time.monotonic() + seconds
    while len(results) < count and time.monotonic() < deadline:
        time.sleep(0.02)
    # A moment longer, to notice results that should not be sent.
    time.sleep(0.15)
    return [body for _, _, body in results]


def check(vendors, number):
    form = {
        "grant_type": "client_credentials",
        "client_id": mocks.DNC_CLIENT_ID,
        "client_secret": mocks.DNC_CLIENT_SECRET,
        "scope": "apioauth",
    }
    token = vendors.post(TOKEN, data=form).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "clientID": mocks.DNC_CLIENT_ID}
    return vendors.post(DNC, json={"accountNumber": [number], "count": 1}, headers=headers)


def call(vendors, number="500000010", key=mocks.BOT_KEY, **changes):
    customer = {
        "case_id": "CPV-10001",
        "customer_number": number,
        "customer_name": "Test Customer",
        "card_name": "Test Card",
        "sales_agent_name": "Test Agent",
        "agency_name": "credora financing brokers llc",
        "agent_code": "A1",
        "dialed": "0",
    }
    body = {
        "data": [customer],
        "process_id": 39,
        "campaign_id": 42,
        "file_name": "sample.csv",
        "retain_previous_agnt_mapping": "true",
    }
    return vendors.post(BOT, json=body | changes, headers={"Authorization": key})


def email(vendors, address, key=mocks.EMAIL_KEY):
    body = {"customerEmail": address, "attemptId": "a1"}
    url = "/powerautomate/workflows/test/triggers/manual/paths/invoke"
    return vendors.post(url, params={"sig": mocks.EMAIL_SIG}, json=body, headers={"x-api-key": key})


@pytest.mark.parametrize(
    ("ending", "status", "message"),
    [
        ("10", "FALSE", ""),
        ("99", "FALSE", ""),
        ("01", "TRUE", ""),
        ("02", None, "Account Number – Not Found"),
        ("03", None, "Service temporarily unavailable"),
    ],
)
def test_dnc_answers_look_like_the_sample(vendors, ending, status, message):
    number = f"05000000{ending}"
    answer = check(vendors, number).json()
    assert answer["ackMessage"] == {"status": "SUCCESS"}
    assert answer["details"] == [
        {"accountNumber": number, "dncrStatus": status, "transactionStatus": message}
    ]


def test_dnc_problems(vendors):
    assert check(vendors, "0500000004").status_code == 500
    assert check(vendors, "0500000006").status_code == 401
    assert check(vendors, "0500000007").json()["ackMessage"]["status"] == "FAILURE"
    started = time.monotonic()
    check(vendors, "0500000005")
    assert time.monotonic() - started >= 0.2
    statuses = [check(vendors, "0500000008").json()["details"][0]["dncrStatus"] for _ in range(2)]
    assert statuses == ["FALSE", "TRUE"]


def test_dnc_needs_the_right_login(vendors):
    assert vendors.post(TOKEN, data={"client_id": "x"}).status_code == 401
    body = {"accountNumber": ["0500000010"], "count": 1}
    assert vendors.post(DNC, json=body).status_code == 401


def test_bot_answer_looks_like_the_sample(vendors, results):
    assert call(vendors).json() == {
        "success": True,
        "Update Record": {"count": "0", "data": []},
        "Inserted Record": {
            "count": "1",
            "data": [{"id": "234", "customer_number": "0500000010"}],
        },
        "total_record_found": 1,
    }
    # The same number again is an update, and the customer is called again.
    again = call(vendors).json()
    assert (again["Update Record"]["count"], again["Inserted Record"]["count"]) == ("1", "0")
    assert again["Update Record"]["data"][0]["id"] == "234"
    assert len(wait_for(results, 2)) == 2


@pytest.mark.parametrize(
    ("ending", "expected"),
    [
        ("10", ["Verification Success"]),
        ("11", ["Verification Failed"]),
        ("12", ["Call Not Success"]),
        ("13", ["Call Not Success"]),
        ("15", []),
        ("16", ["Verification Success"] * 2),
        ("17", ["Verification Success"]),
        ("18", []),
        ("19", ["Verification Success"]),
        ("20", []),
        ("21", ["Something New"]),
        ("22", []),
        ("23", ["Call Back"]),
        ("24", ["Call Back"]),
        ("25", ["Call Back"]),
    ],
)
def test_every_bot_result(vendors, results, ending, expected):
    """In the vendor's format: no call outcome and no call time (plan, D18)."""
    call(vendors, f"5000000{ending}")
    received = wait_for(results, len(expected))
    assert [r["disposition"] for r in received] == expected
    assert all("call_outcome" not in r and "called_at" not in r for r in received)
    assert all((path, key) == ("/bot", "bot") for path, key, _ in results)
    for result in received:
        # The platform must accept every word and field of it.
        bot_result.parse(json.dumps(result).encode())


def test_second_call_is_answered(vendors, results):
    for count in (1, 2):
        call(vendors, "500000014")
        received = wait_for(results, count)
    assert [r["disposition"] for r in received] == ["Call Not Success", "Verification Success"]


@pytest.mark.parametrize(
    ("ending", "second"), [("23", "Verification Success"), ("24", "Call Back")]
)
def test_callbacks(vendors, results, ending, second):
    for count in (1, 2):
        call(vendors, f"5000000{ending}")
        received = wait_for(results, count)
    assert [r["disposition"] for r in received] == ["Call Back", second]
    asked = datetime.fromisoformat(received[0]["callback_at"])
    assert timedelta(minutes=4) < asked - datetime.now(UTC) <= timedelta(minutes=5)


def test_callback_in_the_evening(vendors, results):
    call(vendors, "500000025")
    asked = datetime.fromisoformat(wait_for(results, 1)[0]["callback_at"])
    assert (asked.hour, asked.minute, asked.utcoffset()) == (20, 0, timedelta(hours=4))


def test_late_result_arrives_later(vendors, results):
    call(vendors, "500000017")
    time.sleep(0.3)
    assert results == []
    assert len(wait_for(results, 1)) == 1


def test_bot_problems(vendors):
    assert call(vendors, key="wrong").status_code == 401
    assert call(vendors, "500000018").status_code == 500
    assert call(vendors, "500000022").json()["success"] is False
    missing = call(vendors, "500000020").json()
    assert missing["success"] is True
    assert missing["Inserted Record"]["data"] == missing["Update Record"]["data"] == []
    for wrong in ({"process_id": "39"}, {"file_name": ""}, {"data": []}):
        assert call(vendors, **wrong).status_code == 400


@pytest.mark.parametrize("number", ["568000000", "0500000010", "500100010", "971500000010"])
def test_real_or_badly_written_numbers_are_refused(vendors, number):
    assert call(vendors, number).status_code == 400
    assert check(vendors, "0568000000").status_code == 400
    assert [entry["kind"] for entry in vendors.get("/log").json()] == ["dnc_token"]


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("omar", ["DELIVERED", "SUCCESS"]),
        ("failed", ["DELIVERED", "FAILED"]),
        ("bounced", ["BOUNCED"]),
        ("noresponse", ["DELIVERED", "NO_RESPONSE"]),
        ("noresult", []),
        ("twice", ["SUCCESS", "SUCCESS"]),
        ("late", ["DELIVERED", "SUCCESS"]),
        ("error", []),
        ("refused", []),
        ("timeout", ["DELIVERED", "SUCCESS"]),
    ],
)
def test_every_email_result(vendors, results, word, expected):
    reply = email(vendors, f"{word}@example.com")
    assert reply.status_code == {"error": 500, "refused": 400}.get(word, 202)
    received = wait_for(results, len(expected))
    assert [(r["attempt_id"], r["result"]) for r in received] == [("a1", r) for r in expected]


def test_email_needs_the_key(vendors):
    assert email(vendors, "omar@gmail.com").status_code == 400
    assert email(vendors, "omar@example.com", key="wrong").status_code == 401


def test_reset_cancels_waiting_results(vendors, results):
    call(vendors)
    vendors.post("/reset")
    assert wait_for(results, 1, seconds=0.2) == []
    assert vendors.get("/log").json() == []


def test_overview_lists_every_scenario(vendors):
    overview = vendors.get("/").json()
    assert len(overview["numbers"]) == len(scenarios.NUMBERS)
    used = {result for pair in scenarios.NUMBERS.values() for result in pair}
    assert used == {*scenarios.Dnc, *scenarios.Bot}
