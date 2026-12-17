import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import manage
from app.api.public import inbound
from app.core.contact import normalise_email, normalise_mobile
from app.models import (
    ApiCall,
    ApiClient,
    AuditEntry,
    Case,
    CaseStatus,
    CpvMaster,
    CpvMasterField,
    Role,
    Scope,
)
from app.services import cases
from app.services.api_clients import ApiClientError, create_client, disable_client
from app.services.audit import SERVER_COMMAND, SYSTEM
from app.workflow.status import move
from tests.helpers import add_process, add_user, sign_in

URL = "/api/v1/cases"
FIELDS = {
    "Customer Name": "CUSTOMER_NAME",
    "Mobile Number": "MOBILE",
    "Customer Email": "EMAIL",
    "Application Ref": "REFERENCE",
    "Salary": "TEXT",
}


def add_master(db, process, name="ENBD Cards", fields=FIELDS):
    master = CpvMaster(process_id=process.id, name=name, all_fields=[])
    for order, (field, type_) in enumerate(fields.items()):
        master.all_fields.append(
            CpvMasterField(name=field, field_type=type_, is_masked=False, sort_order=order)
        )
    db.add(master)
    db.commit()
    return master


def body(**changes):
    return {
        "process": "ENBD",
        "cpv_master": "ENBD Cards",
        "submission_id": "1042",
        "Customer Name": "Omar Example",
        "Mobile Number": "050 123 4821",
        "Customer Email": "omar@example.com",
        "Application Ref": "APP-1",
        "Salary": "18500",
    } | changes


@pytest.fixture
def send(client, db):
    """Sends a request like Power Automate does: with the key, without the screens' header."""
    inbound.requests.reset()
    inbound.wrong_keys.reset()
    process = add_process(db)
    add_master(db, process)
    key = create_client(db, SERVER_COMMAND, "Power Automate", Scope.CASES)
    del client.headers["X-Requested-With"]

    def post(data=None, *, key=key, raw=None, ip="20.1.2.3"):
        content = raw if raw is not None else json.dumps(body() if data is None else data)
        headers = {"X-API-Key": key, "X-Real-IP": ip} if key else {"X-Real-IP": ip}
        reply = client.post(URL, content=content, headers=headers)
        db.rollback()
        return reply

    post.process, post.key = process, key
    return post


def test_a_submission_creates_a_case_under_the_right_master(send, db):
    add_master(db, send.process, "ENBD Auto Loans")
    reply = send()
    assert reply.status_code == 201
    case = db.scalar(select(Case))
    assert reply.json() == {
        "case_id": f"CPV-{case.id}",
        "created": True,
        "status": "RECEIVED",
        "missing_fields": [],
        "invalid_fields": [],
    }
    assert db.get(CpvMaster, case.cpv_master_id).name == "ENBD Cards"
    assert (case.mobile, case.email) == ("+971501234821", "omar@example.com")
    assert case.field_values["Mobile Number"] == "050 123 4821"
    assert [(e.to_status, e.triggered_by) for e in case.events] == [("RECEIVED", "Power Automate")]


def test_same_submission_returns_the_first_case(send, db):
    first = send().json()
    again = send(body(**{"Customer Name": "Other"}))
    assert (again.status_code, again.json()["created"]) == (200, False)
    assert again.json()["case_id"] == first["case_id"]
    assert db.scalar(select(func.count(Case.id))) == 1


def test_same_number_from_another_form_is_another_case(send, db):
    add_master(db, send.process, "ENBD Auto Loans")
    add_master(db, add_process(db, "CBD"), "ENBD Cards")
    send()
    assert send(body(cpv_master="ENBD Auto Loans")).status_code == 201
    assert send(body(process="CBD")).status_code == 201


def test_same_submission_at_the_same_moment_creates_one_case(send, client, db):
    def post(_):
        return client.post(URL, json=body(), headers={"X-API-Key": send.key})

    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(post, range(8)))
    assert sorted(r.status_code for r in replies) == [200] * 7 + [201]
    assert len({r.json()["case_id"] for r in replies}) == 1
    assert db.scalar(select(func.count(Case.id))) == 1


@pytest.mark.parametrize("mobile", ["12345", "", None, "+44 7700 900123"])
def test_bad_mobile_goes_to_manual_review(send, db, mobile):
    reply = send(body(**{"Mobile Number": mobile}))
    assert (reply.status_code, reply.json()["status"]) == (201, "MANUAL_REVIEW")
    case = db.scalar(select(Case))
    assert (case.mobile, case.review_reason) == (None, "INVALID_DATA")
    assert [e.to_status for e in case.events] == ["RECEIVED", "MANUAL_REVIEW"]


def test_missing_and_invalid_fields_are_reported(send, db):
    data = body(**{"Customer Email": "not an email"})
    del data["Salary"]
    answer = send(data).json()
    assert (answer["missing_fields"], answer["invalid_fields"]) == (["Salary"], ["Customer Email"])
    case = db.scalar(select(Case))
    assert case.status == "RECEIVED"
    assert case.events[0].details == {
        "missing_fields": ["Salary"],
        "invalid_fields": ["Customer Email"],
    }


def test_numbers_keep_their_digits(send, db):
    raw = json.dumps(body(submission_id=7, Salary="@")).replace('"@"', "18500.50")
    assert send(raw=raw).status_code == 201
    case = db.scalar(select(Case))
    assert (case.submission_id, case.field_values["Salary"]) == ("7", "18500.50")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (body(process="XYZ"), 'no process named "XYZ"'),
        (body(process="enbd"), 'no process named "enbd"'),
        (body(cpv_master="Loans"), 'no CPV Master named "Loans"'),
        (body(submission_id=" "), '"submission_id" is missing'),
        (body(submission_id="1" * 101), "longer than 100"),
        (body(Salry="1"), 'no field named "Salry"'),
        (body(Salary=["1"]), "must be a text"),
        (body(Salary="1" * 4001), "longer than 4000"),
        ([], "one JSON object"),
    ],
)
def test_unusable_request_is_explained_and_not_saved(send, db, data, message):
    reply = send(data)
    assert reply.status_code == 422
    assert message in reply.json()["detail"]
    assert db.scalar(select(func.count(Case.id))) == 0


def test_broken_and_oversized_requests(send):
    assert send(raw="{oops").status_code == 400
    assert send(raw="[" * 100_000).status_code == 400
    assert send(raw='{"a": 1, "a": 2}').status_code == 422
    assert send(raw="x" * (inbound.MAX_BODY + 1)).status_code == 413


def test_strange_characters_cannot_break_saving(send, db):
    raw = json.dumps(body()).replace("Omar Example", "Omar\\u0000 \\ud800 \\u0639\\u0645\\u0631")
    assert send(raw=raw).status_code == 201
    assert db.scalar(select(Case)).field_values["Customer Name"] == "Omar ? عمر"


def test_key_is_needed(send, client, db):
    assert send(key=None).status_code == 401
    assert send(key="cpv_wrong").status_code == 401
    disable_client(db, SERVER_COMMAND, "Power Automate")
    assert send().status_code == 401
    assert db.scalar(select(func.count(Case.id))) == 0


def test_signed_in_user_cannot_send_cases_and_key_cannot_open_screens(send, client, db):
    headers = {"X-API-Key": send.key, "X-Requested-With": "cpv"}
    assert client.get("/api/app/cpv-masters", headers=headers).status_code == 401
    client.headers["X-Requested-With"] = "cpv"
    sign_in(client, add_user(db, "admin@example.com", Role.ADMIN))
    assert client.post(URL, json=body()).status_code == 401


def test_key_can_be_limited_to_processes_and_addresses(send, db):
    add_master(db, add_process(db, "CBD"), "CBD Cards")
    key = create_client(db, SERVER_COMMAND, "CBD flow", Scope.CASES, ["CBD"], ["20.0.0.0/8"])
    cbd = body(process="CBD", cpv_master="CBD Cards")
    assert send(cbd, key=key).status_code == 201
    assert send(cbd, key=key, ip="21.0.0.1").status_code == 403
    assert send(cbd, key=key, ip="").status_code == 403
    assert send(key=key).status_code == 403


def test_too_many_requests_are_refused(send, monkeypatch, db):
    monkeypatch.setattr(inbound.requests, "limit", 1)
    monkeypatch.setattr(inbound.wrong_keys, "limit", 1)
    assert send().status_code == 201
    assert (send().status_code, send().headers["Retry-After"]) == (429, "60")
    assert [send(key="x").status_code for _ in range(3)] == [401, 429, 429]
    assert db.scalar(select(func.count(ApiCall.id))) == 2


def test_every_request_is_logged_without_customer_data(send, db):
    send()
    send(body(submission_id="2", Unknown="Secret Person"))
    send(key="cpv_wrong")
    calls = list(db.scalars(select(ApiCall).order_by(ApiCall.id)))
    assert [c.http_status for c in calls] == [201, 422, 401]
    assert calls[0].case_id == db.scalar(select(Case.id))
    assert (calls[0].api_client_id is None, calls[2].api_client_id) == (False, None)
    assert '"Mobile Number": "•••••• 4821"' in calls[0].request
    everything = "".join(c.request + c.response for c in calls)
    for private in ("Omar", "omar@", "0501234821", "18500", "Secret Person", "cpv_wrong", send.key):
        assert private not in everything


def test_customer_data_is_encrypted_and_not_in_the_audit_log(send, db):
    number = send().json()["case_id"]
    stored = db.execute(text("SELECT field_values || mobile || email FROM cases")).scalar()
    entry = db.scalar(select(AuditEntry).where(AuditEntry.entity_id == number))
    assert (entry.action, entry.actor_type, entry.field) == ("CASE_RECEIVED", "API_CLIENT", None)
    for private in ("Omar", "omar@example.com", "501234821"):
        assert private not in stored


def test_unexpected_error_saves_nothing_and_hides_details(send, db, monkeypatch, caplog):
    def broken(*_):
        raise RuntimeError("Omar Example")

    monkeypatch.setattr(cases, "receive", broken)
    reply = send()
    assert reply.status_code == 500
    assert "Omar" not in reply.text + caplog.text
    assert "RuntimeError" in caplog.text


def test_case_cannot_skip_steps(send, db):
    send()
    case = db.scalar(select(Case))
    with pytest.raises(ValueError, match="cannot move"):
        move(case, CaseStatus.CPV_SUCCESS, SYSTEM)
    assert case.status == "RECEIVED"


def test_figures_on_the_master_list(send, client, db, moving_clock):
    # "Today" starts at midnight in Dubai, which is 20:00 UTC.
    now = datetime.now(UTC)
    evening = now.replace(hour=19, minute=59, second=0) + timedelta(days=1)
    moving_clock.ahead = evening - now
    send(body(submission_id="1"))
    moving_clock.move(minutes=5)
    send(body(submission_id="2", **{"Mobile Number": "1"}))
    client.headers["X-Requested-With"] = "cpv"
    sign_in(client, add_user(db, "admin@example.com", Role.ADMIN))
    master = client.get("/api/app/cpv-masters").json()["masters"][0]
    assert (master["cases_today"], master["cases_to_review"]) == (1, 1)
    assert master["last_case_at"] is not None


@pytest.mark.parametrize(
    "typed",
    [
        "0501234567",
        "050 123 4567",
        "050-123-4567",
        "501234567",
        "971501234567",
        "00971501234567",
        "+971 (0)50 123 4567",
        "‪+971 50 123 4567‬",
        "٠٥٠١٢٣٤٥٦٧",
    ],
)
def test_uae_mobiles_are_written_the_same_way(typed):
    assert normalise_mobile(typed) == "+971501234567"


@pytest.mark.parametrize("typed", ["", "04 123 4567", "05012345678", "050123456", "abc", "+1 5551"])
def test_other_numbers_are_not_mobiles(typed):
    assert normalise_mobile(typed) is None


def test_email_addresses():
    assert normalise_email(" omar@example.com ") == "omar@example.com"
    assert normalise_email("omar@") is None


def test_key_commands(db, monkeypatch, capsys):
    add_process(db)

    def run(command, *answers):
        replies = iter(answers)
        monkeypatch.setattr("builtins.input", lambda _: next(replies))
        code = manage.main([command])
        return code, capsys.readouterr().out

    code, shown = run("create-api-key", "Flow", "1", "ENBD", "20.1.2.3")
    key = next(word for word in shown.split() if word.startswith("cpv_"))
    assert code == 0
    stored = db.scalar(select(ApiClient))
    assert key not in stored.key_hash
    assert stored.allowed_ips == ["20.1.2.3/32"]
    assert run("create-api-key", "Flow", "1", "", "")[0] == 1
    assert run("create-api-key", "Flow 2", "1", "XYZ", "")[0] == 1
    assert run("create-api-key", "Flow 2", "1", "", "nonsense")[0] == 1
    assert "Flow | CASES | " + key[:12] in run("list-api-keys")[1]
    assert run("disable-api-key", "Flow")[0] == 0
    assert run("disable-api-key", "Flow")[0] == 1
    assert run("create-api-key", "Flow", "1", "", "")[0] == 0
    entries = db.scalars(select(AuditEntry).where(AuditEntry.entity_type == "api_client"))
    assert all(key not in str(entry.new_value) for entry in entries)


def test_name_of_a_key_is_needed(db: Session):
    with pytest.raises(ApiClientError):
        create_client(db, SERVER_COMMAND, "", Scope.CASES)
