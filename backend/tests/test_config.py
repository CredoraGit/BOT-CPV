import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from app.core.settings import Settings
from app.models import ApiCall, AuditEntry, Role
from tests.helpers import add_user, sign_in

PROCESSES = "/api/app/processes"
MASTERS = "/api/app/cpv-masters"
REQUEST = (
    "POST https://api.vendor.com/send\n"
    "Authorization: Bearer {{secret:EIB_KEY}}\n"
    "Content-Type: application/json\n\n"
    '{"email": "{{Customer Email}}", "name": "{{Customer Name}}", "case": "{{case_id}}"}'
)
FIELDS = [
    {"name": "Customer Name", "type": "CUSTOMER_NAME"},
    {"name": "Mobile Number", "type": "MOBILE", "masked": True},
    {"name": "Customer Email", "type": "EMAIL"},
    {"name": "Emirates ID", "masked": True},
]


@pytest.fixture
def admin(client, db, vendor):
    admin = add_user(db, "admin@example.com", Role.ADMIN)
    sign_in(client, admin)
    return admin


def process_form(**values):
    return {
        "name": "EIB",
        "description": "",
        "dnc_enabled": True,
        "retry_count": 2,
        "retry_gap_minutes": 60,
        "calling_days": [6, 1, 2, 3, 4, 5],
        "calling_from": "09:00",
        "calling_to": "18:00",
        "bot_process_id": None,
        "email_api": None,
    } | values


def email_api(raw=REQUEST):
    return {"name": "Email CPV", "description": "", "raw_request": raw}


def create_process(client, **values):
    reply = client.post(PROCESSES, json=process_form(**values))
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def master_form(process_id, **values):
    return {"process_id": process_id, "name": "EIB Cards", "fields": FIELDS} | values


def create_master(client, process_id, **values):
    reply = client.post(MASTERS, json=master_form(process_id, **values))
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def changes(db, action, entity_id):
    db.rollback()
    query = select(AuditEntry).where(
        AuditEntry.action == action, AuditEntry.entity_id == str(entity_id)
    )
    return [(e.field, e.old_value, e.new_value) for e in db.scalars(query.order_by(AuditEntry.id))]


def test_normal_user_cannot_see_or_change_configuration(client, db):
    sign_in(client, add_user(db))
    calls = [("GET", PROCESSES), ("POST", PROCESSES), ("PUT", f"{PROCESSES}/1")]
    calls += [("POST", f"{PROCESSES}/check-email-api"), ("POST", f"{PROCESSES}/1/test-email-api")]
    calls += [("GET", MASTERS), ("POST", MASTERS), ("PUT", f"{MASTERS}/1")]
    for method, url in calls:
        assert client.request(method, url, json={}).status_code == 403, url


def test_the_processes_and_masters_of_the_design_can_be_set_up(client, admin):
    design = {
        "ENBD": ["ENBD Cards", "ENBD Personal Loans", "ENBD Auto Loans"],
        "CBD": ["CBD Personal Loans"],
        "FAB": ["FAB Cards"],
        "RAK": ["RAK Cards"],
        "DIB": ["DIB Auto Finance"],
        "EIB": [],
    }
    for name, masters in design.items():
        process_id = create_process(client, name=name, email_api=email_api())
        for master in masters:
            create_master(client, process_id, name=master)
    saved = client.get(PROCESSES).json()["processes"]
    assert {p["name"]: len(p["masters"]) for p in saved} == {k: len(v) for k, v in design.items()}
    assert saved[0]["calling_days"] == [1, 2, 3, 4, 5, 6]
    assert (saved[0]["calling_from"], saved[0]["calling_to"]) == ("09:00", "18:00")
    page = client.get(MASTERS).json()
    assert len(page["masters"]) == 7
    assert page["masters"][0]["fields"][1] == {
        "name": "Mobile Number",
        "type": "MOBILE",
        "masked": True,
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"name": " "},
        {"retry_count": 3},
        {"retry_gap_minutes": 4},
        {"calling_days": [0]},
        {"calling_from": "18:00"},
        {"calling_from": "late"},
    ],
)
def test_invalid_process_is_refused(client, admin, bad):
    assert client.post(PROCESSES, json=process_form(**bad)).status_code in (400, 422)


def test_process_names_must_be_different(client, admin):
    create_process(client)
    reply = client.post(PROCESSES, json=process_form(name="eib"))
    assert "already has this name" in reply.json()["detail"]


def test_process_changes_are_recorded_without_the_request_text(client, db, admin):
    process_id = create_process(client)
    form = process_form(retry_count=1, calling_days=[], email_api=email_api())
    for _ in range(2):
        assert client.put(f"{PROCESSES}/{process_id}", json=form).status_code == 200
    assert changes(db, "PROCESS_CHANGED", process_id) == [
        ("Retry count", "2", "1"),
        ("Calling hours", "Mon, Tue, Wed, Thu, Fri, Sat 09:00-18:00", "Not set"),
        ("Email CPV API", None, "Email CPV"),
        ("Email CPV API request", None, "Changed: https://api.vendor.com/send"),
    ]


def test_request_is_encrypted_and_keys_are_never_returned(client, db, admin):
    create_process(client, email_api=email_api())
    assert "vendor.com" not in db.scalar(text("SELECT raw_request FROM process_apis"))
    page = client.get(PROCESSES)
    assert page.json()["secret_names"] == ["EIB_KEY"]
    assert "real-key-1" not in page.text


def test_request_is_checked_before_saving(client, admin):
    bad = REQUEST.replace("{{secret:EIB_KEY}}", "abc")
    body = {"process_id": None, "raw_request": bad}
    assert client.post(f"{PROCESSES}/check-email-api", json=body).status_code == 400
    assert client.post(PROCESSES, json=process_form(email_api=email_api(bad))).status_code == 400
    body["raw_request"] = REQUEST
    assert client.post(f"{PROCESSES}/check-email-api", json=body).status_code == 204


def test_request_and_fields_must_match_in_both_directions(client, admin):
    process_id = create_process(client)
    create_master(client, process_id)
    wrong = REQUEST.replace("{{Customer Email}}", "{{customer email}}")
    form = process_form(email_api=email_api(wrong))
    reply = client.put(f"{PROCESSES}/{process_id}", json=form)
    assert '"EIB Cards" has no field' in reply.json()["detail"]

    form = process_form(email_api=email_api())
    assert client.put(f"{PROCESSES}/{process_id}", json=form).status_code == 200
    without_email = master_form(process_id, name="EIB Loans", fields=FIELDS[:2])
    assert "{{Customer Email}}" in client.post(MASTERS, json=without_email).json()["detail"]


def test_removed_field_is_kept_and_can_return(client, db, admin):
    process_id = create_process(client)
    master_id = create_master(client, process_id)

    def save(fields):
        body = master_form(process_id, fields=fields)
        assert client.put(f"{MASTERS}/{master_id}", json=body).status_code == 200
        return [f["name"] for f in client.get(MASTERS).json()["masters"][0]["fields"]]

    count = text("SELECT count(*) FROM cpv_master_fields")
    assert save([FIELDS[1], FIELDS[0]]) == ["Mobile Number", "Customer Name"]
    assert db.scalar(count) == 4
    assert save([*FIELDS[:3], {"name": "Emirates ID"}])[-1] == "Emirates ID"
    assert db.scalar(count) == 4
    assert changes(db, "CPV_MASTER_CHANGED", master_id) == [
        ("Field: Customer Email", "Email", None),
        ("Field: Emirates ID", "Text, masked", None),
        ("Field: Customer Email", None, "Email"),
        ("Field: Emirates ID", None, "Text"),
    ]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (FIELDS[:1], "type Mobile"),
        ([*FIELDS, {"name": "Second", "type": "MOBILE"}], "type Mobile"),
        ([*FIELDS, {"name": "Second", "type": "EMAIL"}], "Only one field"),
        ([*FIELDS, {"name": "emirates id"}], "twice"),
        ([*FIELDS, {"name": "Submission_ID"}], "used by the system"),
    ],
)
def test_invalid_fields_are_explained(client, admin, fields, message):
    process_id = create_process(client)
    reply = client.post(MASTERS, json=master_form(process_id, fields=fields))
    assert reply.status_code == 400
    assert message in reply.json()["detail"]


@pytest.mark.parametrize("name", ["", "a{{b", "secret:X", "two\nlines", "x" * 101])
def test_unusable_field_name_is_refused(client, admin, name):
    process_id = create_process(client)
    body = master_form(process_id, fields=[*FIELDS, {"name": name}])
    assert client.post(MASTERS, json=body).status_code == 422


def test_bot_settings_are_saved_and_checked(client, db, admin):
    process_id = create_process(client, bot_process_id=39)
    bot = {
        "bot_campaign_id": 42,
        "bot_file_name": " sample (5).csv ",
        "bot_card_name_field": "Emirates ID",
        "bot_sales_agent_field": None,
        "bot_agent_code_field": "",
    }
    master_id = create_master(client, process_id, **bot)
    saved = client.get(MASTERS).json()["masters"][0]
    assert {name: saved[name] for name in bot} == bot | {"bot_agent_code_field": None}
    assert "(.env)" in saved["no_calls_because"]
    assert client.get(PROCESSES).json()["processes"][0]["bot_process_id"] == 39
    assert ("Bot campaign ID", None, "42") in changes(db, "CPV_MASTER_CREATED", master_id)

    wrong = master_form(process_id, name="Other", bot_card_name_field="Nothing")
    assert "does not exist" in client.post(MASTERS, json=wrong).json()["detail"]
    for bad in ({"bot_campaign_id": 0}, {"bot_file_name": "x" * 256}):
        assert client.post(MASTERS, json=master_form(process_id, **bad)).status_code == 422


def test_master_names_and_process(client, admin):
    first, second = create_process(client), create_process(client, name="CBD")
    master_id = create_master(client, first)
    create_master(client, second)
    assert client.post(MASTERS, json=master_form(first, name="eib cards")).status_code == 400
    assert client.put(f"{MASTERS}/{master_id}", json=master_form(second)).status_code == 400
    assert client.put(f"{MASTERS}/0", json=master_form(first)).status_code == 400
    assert client.post(MASTERS, json=master_form(0)).status_code == 400


@pytest.fixture
def mail_server(vendor):
    """A small local server that stands in for the vendor."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            server.received.append((dict(self.headers), json.loads(body)))
            time.sleep(server.delay)
            self.send_response(server.status)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()
            self.wfile.write(f"key was {self.headers['Authorization']}".encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.received, server.status, server.delay = [], 200, 0
    server.address = f"http://127.0.0.1:{server.server_port}"
    vendor(email_api_hosts=server.address, email_api_timeout_seconds=0.5)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def run_test(client, server, masters=True):
    raw = REQUEST.replace("https://api.vendor.com", server.address)
    process_id = create_process(client, email_api=email_api(raw))
    if masters:
        create_master(client, process_id)
    reply = client.post(f"{PROCESSES}/{process_id}/test-email-api")
    api = client.get(PROCESSES).json()["processes"][0]["email_api"]
    return process_id, reply.json(), api


def test_test_email_goes_to_the_admin_only(client, db, admin, mail_server):
    process_id, result, api = run_test(client, mail_server)
    headers, body = mail_server.received[0]
    assert body == {"email": "admin@example.com", "name": "Test Customer", "case": "TEST"}
    assert headers["Authorization"] == "Bearer real-key-1"
    assert result["ok"] and api["last_test_ok"]
    assert "real-key-1" not in result["message"]
    entry = db.scalar(
        select(AuditEntry).where(
            AuditEntry.action == "EMAIL_API_TESTED", AuditEntry.entity_id == str(process_id)
        )
    )
    assert entry.details["http_status"] == 200
    assert entry.details["endpoint"] == f"{mail_server.address}/send"
    call = db.scalar(select(ApiCall))
    assert (call.api, call.http_status, call.process_id) == ("EMAIL_TEST", 200, process_id)
    assert "{{secret:EIB_KEY}}" in call.request
    assert call.response == "key was Bearer ••••••"
    stored = db.execute(text("SELECT request || response FROM api_call_log")).scalar()
    assert "Bearer" not in stored


@pytest.mark.parametrize(("status", "delay"), [(500, 0), (302, 0), (200, 1)])
def test_failed_test_is_shown(client, admin, mail_server, status, delay):
    mail_server.status, mail_server.delay = status, delay
    _, result, api = run_test(client, mail_server)
    assert (result["ok"], api["last_test_ok"]) == (False, False)
    assert len(mail_server.received) == 1


def test_changing_the_request_clears_the_last_test(client, admin, mail_server):
    process_id, _, api = run_test(client, mail_server)
    changed = email_api(api["raw_request"].replace("/send", "/send2"))
    client.put(f"{PROCESSES}/{process_id}", json=process_form(email_api=changed))
    api = client.get(PROCESSES).json()["processes"][0]["email_api"]
    assert (api["last_test_ok"], api["last_test_at"]) == (None, None)


def test_test_needs_fields_to_fill_in(client, admin, mail_server):
    _, result, _ = run_test(client, mail_server, masters=False)
    assert "Create a CPV Master" in result["detail"]
    assert mail_server.received == []


def test_unreachable_server_is_explained(client, db, admin, vendor):
    vendor(email_api_hosts="http://127.0.0.1:1")
    raw = REQUEST.replace("https://api.vendor.com", "http://127.0.0.1:1")
    process_id = create_process(client, email_api=email_api(raw))
    create_master(client, process_id)
    reply = client.post(f"{PROCESSES}/{process_id}/test-email-api").json()
    assert reply == {"ok": False, "message": "The server could not be reached."}
    call = db.scalar(select(ApiCall))
    assert (call.http_status, call.response) == (None, reply["message"])


def test_badly_written_keys_stop_the_start_without_being_shown(monkeypatch):
    monkeypatch.setenv("EMAIL_API_SECRETS", "lowercase=my-real-key")
    with pytest.raises(ValidationError) as error:
        Settings()
    assert "my-real-key" not in str(error.value)
