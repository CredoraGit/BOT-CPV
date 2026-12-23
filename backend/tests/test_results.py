"""Call results sent to us, and the retries that follow (plan, sections 2.2 and 2.4)."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.api.public import inbound
from app.core import clock
from app.integrations import bot, bot_result
from app.main import app
from app.models import ApiCall, BotCallAttempt, Case, Scope, Transcript
from app.services.api_clients import create_client
from app.services.audit import SERVER_COMMAND
from app.workflow import engine
from tests.world import log_of

URL = "/api/v1/callbacks/bot"
VERIFIED = {"call_outcome": "CONNECTED", "disposition": "SUCCESS"}
NO_ANSWER = {"call_outcome": "NO_ANSWER", "disposition": "NOT_SUCCESSFUL"}


@pytest.fixture
def vendor(world, db):
    """Sends results like the calling system does."""
    inbound.requests.reset()
    inbound.wrong_keys.reset()
    key = create_client(db, SERVER_COMMAND, "Calling system", Scope.BOT_RESULT)
    client = TestClient(app, base_url="https://testserver")

    def send(case_id=None, /, *, key=key, raw=None, **values):
        body = dict(values)
        if case_id is not None:
            db.rollback()
            mobile = db.get(Case, case_id).mobile.replace("+971", "0")
            body = {
                "case_id": f"CPV-{case_id}",
                "customer_number": mobile,
                "called_at": clock.now().isoformat(),
            } | body
        content = json.dumps(body) if raw is None else raw
        reply = client.post(URL, content=content, headers={"X-API-Key": key} if key else {})
        db.rollback()
        return reply

    send.key = key
    return send


def called(world, ending="10"):
    case_id = world.add(ending)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    return case_id


def test_verified_customer(world, vendor, db):
    case_id = called(world)
    words = "Bot: Is your number 0500000010? Customer: Yes"
    reply = vendor(case_id, **VERIFIED, duration_seconds=95, transcript=words)
    assert (reply.status_code, reply.json()) == (200, {"received": True})
    case = world.case(case_id)
    assert (case.status, case.next_action_at) == ("CPV_SUCCESS", None)
    assert case.events[-1].triggered_by == "Calling system"
    assert world.attempts(case_id) == ["DONE"]
    attempt = db.scalar(select(BotCallAttempt))
    assert (attempt.call_outcome, attempt.disposition) == ("CONNECTED", "SUCCESS")
    assert attempt.duration_seconds == 95
    assert db.get(Transcript, attempt.id).content == words


def test_customer_who_does_not_confirm_goes_to_manual_review(world, vendor, db):
    case_id = called(world)
    vendor(
        case_id,
        call_outcome="CONNECTED",
        disposition="FAILED",
        failure_reason="Did not apply for this card",
    )
    case = world.case(case_id)
    assert (case.status, case.review_reason) == ("MANUAL_REVIEW", "CPV_FAILED")
    assert db.scalar(select(BotCallAttempt.failure_reason)) == "Did not apply for this card"


# --- Retries ---------------------------------------------------------------------------------


@pytest.mark.parametrize("retries", [0, 1, 2])
def test_retries_stop_at_the_limit(world, vendor, db, retries):
    world.process.retry_count = retries
    db.commit()
    case_id = called(world)
    for _ in range(retries):
        vendor(case_id, **NO_ANSWER)
        assert world.status(case_id)[0] == "CPV_CALL_FAILED"
        world.clock.move(minutes=59)
        world.work()
        assert world.status(case_id)[0] == "CPV_CALL_FAILED"
        world.clock.move(minutes=2)
        world.work()
        assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    vendor(case_id, call_outcome="BUSY", disposition="NOT_SUCCESSFUL")
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    world.clock.move(days=3)
    world.work()
    assert len(log_of("bot_call")) == 1 + retries


def test_second_call_can_succeed(world, vendor):
    case_id = called(world)
    vendor(case_id, **NO_ANSWER)
    world.clock.move(minutes=61)
    world.work()
    vendor(case_id, **VERIFIED)
    assert world.status(case_id)[0] == "CPV_SUCCESS"
    assert world.attempts(case_id) == ["DONE", "DONE"]
    events = world.case(case_id).events
    assert [(e.to_status, e.reason) for e in events[3:]] == [
        ("BOT_CALL_IN_PROGRESS", None),
        ("CPV_CALL_FAILED", "NO_ANSWER"),
        ("BOT_CALL_QUEUED", None),
        ("BOT_CALL_IN_PROGRESS", None),
        ("CPV_SUCCESS", None),
    ]


def test_retry_after_closing_time_waits_for_the_next_opening(world, vendor, db):
    world.process.calling_to = time(12, 30)
    db.commit()
    case_id = called(world)
    vendor(case_id, **NO_ANSWER)
    opening = world.case(case_id).next_action_at.astimezone(clock.GST)
    assert (opening.day, opening.hour, opening.minute) == (3, 9, 0)
    world.clock.move(hours=20)
    world.work()
    assert len(log_of("bot_call")) == 1
    world.clock.move(hours=1, minutes=1)
    world.work()
    assert len(log_of("bot_call")) == 2


def test_customer_who_joins_dnc_is_not_called_again(world, vendor):
    case_id = called(world, "08")
    vendor(case_id, **NO_ANSWER)
    world.clock.move(minutes=61)
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert len(log_of("bot_call")) == 1


def test_result_that_arrives_while_a_worker_holds_the_case(world, vendor, db):
    """The worker must not start the retry before the gap is over."""
    case_id = called(world)
    world.clock.move(minutes=60, seconds=1)
    claimed = engine.claim(db)
    vendor(case_id, called_at=world_time(-60), **NO_ANSWER)
    engine.run(db, claimed)
    assert world.status(case_id)[0] == "CPV_CALL_FAILED"


def world_time(minutes):
    return (clock.now() + timedelta(minutes=minutes)).isoformat()


def test_a_finished_call_frees_its_slot_and_number(world, vendor, configure):
    configure(max_calls_per_process=1)
    first, second = world.add("30"), world.add("30")
    world.work()
    vendor(first, **VERIFIED)
    world.clock.move(seconds=16)
    world.work()
    assert world.status(second)[0] == "BOT_CALL_IN_PROGRESS"


# --- Twice, late or unexpected ---------------------------------------------------------------


def test_same_result_twice(world, vendor):
    case_id = called(world)
    sent = {**NO_ANSWER, "called_at": world_time(0)}
    assert vendor(case_id, **sent).status_code == 200
    assert vendor(case_id, **sent).status_code == 409
    world.clock.move(minutes=61)
    world.work()
    # The old result again, while the second call is open: it must not end that call.
    assert vendor(case_id, **sent).status_code == 409
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    assert len(world.case(case_id).events) == 7


def test_same_result_many_times_at_once(world, vendor, db):
    case_id = called(world)
    content = {
        "case_id": f"CPV-{case_id}",
        "customer_number": "0500000010",
        "called_at": world_time(0),
    } | NO_ANSWER
    db.rollback()
    client = TestClient(app, base_url="https://testserver")
    with ThreadPoolExecutor(8) as pool:
        replies = list(
            pool.map(
                lambda _: client.post(URL, json=content, headers={"X-API-Key": vendor.key}),
                range(8),
            )
        )
    assert sorted(r.status_code for r in replies) == [200] + [409] * 7
    assert world.status(case_id)[0] == "CPV_CALL_FAILED"


def test_late_result_is_used_while_the_case_still_waits(world, vendor):
    case_id = called(world)
    when = world_time(0)
    world.clock.move(minutes=65)
    assert vendor(case_id, called_at=when, **VERIFIED).status_code == 200
    assert world.status(case_id)[0] == "CPV_SUCCESS"


def test_late_result_after_the_timeout_is_only_kept(world, vendor, db, configure):
    configure(bot_no_answer_minutes=0)
    case_id = called(world)
    when = world_time(0)
    world.clock.move(minutes=61)
    world.work()
    assert vendor(case_id, called_at=when, **VERIFIED).status_code == 200
    case = world.case(case_id)
    assert (case.status, case.failure_reason) == ("TECH_ERROR", "BOT_NO_RESULT")
    last = case.events[-1]
    assert (last.reason, last.details["disposition"]) == ("LATE_RESULT", "SUCCESS")
    assert db.scalar(select(BotCallAttempt.disposition)) == "SUCCESS"
    assert vendor(case_id, called_at=when, **VERIFIED).status_code == 409


def test_late_result_never_ends_a_newer_call_to_the_same_number(world, vendor, configure):
    configure(bot_no_answer_minutes=0)
    first, second = world.add(), world.add()
    world.work()
    when = world_time(0)
    world.clock.move(minutes=61)
    world.work()
    world.clock.move(seconds=16)
    world.work()
    assert world.status(second)[0] == "BOT_CALL_IN_PROGRESS"
    vendor(first, called_at=when, **VERIFIED)
    assert world.status(first)[0] == "TECH_ERROR"
    assert world.status(second)[0] == "BOT_CALL_IN_PROGRESS"
    vendor(second, **VERIFIED)
    assert world.status(second)[0] == "CPV_SUCCESS"


def test_result_that_is_faster_than_the_answer_to_our_request(world, vendor, monkeypatch):
    real = bot.start_call
    replies = []

    def slow(call):
        answer = real(call)
        # Sent by another system, so from another thread.
        sender = threading.Thread(target=lambda: replies.append(send()))
        sender.start()
        sender.join()
        return answer

    def send():
        body = {
            "case_id": log_of("bot_call")[0]["request"]["data"][0]["case_id"],
            "customer_number": "0500000010",
            "called_at": world_time(0),
        } | VERIFIED
        client = TestClient(app, base_url="https://testserver")
        return client.post(URL, json=body, headers={"X-API-Key": vendor.key})

    monkeypatch.setattr(engine.bot, "start_call", slow)
    case_id = world.add()
    world.work()
    assert replies[0].status_code == 200
    assert (world.status(case_id)[0], world.attempts(case_id)) == ("CPV_SUCCESS", ["DONE"])


@pytest.mark.parametrize(
    "words",
    [
        {"call_outcome": "CONNECTED", "disposition": "SOMETHING_NEW"},
        {"call_outcome": "VOICEMAIL", "disposition": "NOT_SUCCESSFUL"},
        # A contradiction: nobody can be verified without answering.
        {"call_outcome": "NO_ANSWER", "disposition": "SUCCESS"},
        {"call_outcome": "BUSY", "disposition": "FAILED", "failure_reason": "No"},
        {"call_outcome": "BUSY", "disposition": "Call Back", "callback_at": "2030-01-03T10:00"},
    ],
)
def test_result_we_do_not_understand_is_a_tech_error(world, vendor, words):
    case_id = called(world)
    assert vendor(case_id, **words).status_code == 200
    assert world.status(case_id) == ("TECH_ERROR", "BOT_UNKNOWN_RESULT")


@pytest.mark.parametrize(
    "wrong",
    [
        {"case_id": "CPV-99999"},
        {"case_id": "10000"},
        {"customer_number": "0500000077"},
        {"called_at": "2030-01-02T01:00:00Z"},
        {"called_at": "2030-01-02T23:00:00Z"},
    ],
)
def test_result_of_a_call_we_did_not_request(world, vendor, wrong):
    case_id = called(world)
    assert vendor(case_id, **(VERIFIED | wrong)).status_code == 404
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


# --- Format ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wrong", "named"),
    [
        ({"case_id": ""}, "case_id"),
        ({"case_id": None}, "case_id"),
        ({"case_id": "ABC-10001"}, "case_id"),
        ({"case_id": "CPV-"}, "case_id"),
        ({"customer_number": "12345"}, "customer_number"),
        ({"called_at": "yesterday"}, "called_at"),
        ({"called_at": "0001-01-01T00:00:00Z"}, "called_at"),
        ({"call_outcome": ["BUSY"]}, "call_outcome"),
        ({"callback_at": "tomorrow"}, "callback_at"),
        ({"disposition": ["SUCCESS"]}, "disposition"),
        ({"duration_seconds": -1}, "duration_seconds"),
        ({"transcript": {"a": 1}}, "transcript"),
    ],
)
def test_wrong_format_names_the_field_but_not_its_value(world, vendor, wrong, named):
    case_id = called(world)
    reply = vendor(case_id, **(VERIFIED | wrong))
    assert (reply.status_code, reply.json()) == (
        422,
        {"detail": f"Missing or not valid: {named}."},
    )
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


@pytest.mark.parametrize("raw", ["", "nonsense", "[]", "null", "1", "[" * 100_000, "\xff"])
def test_nonsense_is_refused(vendor, raw):
    assert vendor(raw=raw).status_code == 422


def test_small_differences_in_writing_are_accepted():
    body = {
        "case_id": 10001,
        "customer_number": 500000010,
        "called_at": "2030-01-02 12:00:00",
        "call_outcome": "no answer",
        "disposition": "Not_Successful",
        "failure_reason": None,
        "duration_seconds": "0",
        "recording": "ignored",
    }
    result = bot_result.parse(json.dumps(body).encode())
    assert (result.case_id, result.mobile) == (10001, "+971500000010")
    for written in ("CPV-10001", "cpv-10001", " CPV 10001 "):
        assert bot_result.parse(json.dumps(body | {"case_id": written}).encode()).case_id == 10001
    assert (result.outcome, result.disposition) == ("NO_ANSWER", "NOT_SUCCESSFUL")
    # Without a time zone, Dubai time is meant.
    assert result.called_at == datetime.fromisoformat("2030-01-02T08:00:00+00:00")


def test_result_survives_odd_and_very_long_texts(world, vendor, db):
    case_id = called(world)
    odd = "\0نعم 👍 " + "x" * 250_000
    assert vendor(case_id, **VERIFIED, transcript=odd, failure_reason=odd).status_code == 200
    assert db.scalar(select(Transcript.content)).startswith("نعم 👍")


# --- Security --------------------------------------------------------------------------------


def test_only_a_result_key_may_send_results(world, vendor, db):
    case_id = called(world)
    cases_key = create_client(db, SERVER_COMMAND, "Forms", Scope.CASES)
    for key in (None, "wrong", cases_key):
        assert vendor(case_id, key=key, **VERIFIED).status_code == 401
    world.add_process("RAK")
    other_bank = create_client(db, SERVER_COMMAND, "RAK bot", Scope.BOT_RESULT, ["RAK"])
    assert vendor(case_id, key=other_bank, **VERIFIED).status_code == 404
    other_place = create_client(db, SERVER_COMMAND, "Far bot", Scope.BOT_RESULT, ips=["20.0.0.1"])
    assert vendor(case_id, key=other_place, **VERIFIED).status_code == 403
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    client = TestClient(app, base_url="https://testserver")
    assert client.post("/api/v1/cases", headers={"X-API-Key": vendor.key}).status_code == 401


def test_results_are_logged_and_stored_without_readable_customer_data(world, vendor, db):
    case_id = called(world)
    secret = "Omar said 0500000010 and his mother is Fatima"
    vendor(case_id, **VERIFIED, transcript=secret, failure_reason=secret)
    entry = db.scalar(select(ApiCall).where(ApiCall.api == "BOT_RESULT"))
    assert (entry.http_status, entry.case_id, entry.process_id) == (200, case_id, world.process.id)
    assert "SUCCESS" in entry.request
    for private in ("500000010", "Omar", "Fatima"):
        assert private not in entry.request + entry.response
    for table in ("transcripts", "bot_call_attempts", "case_events", "api_call_log"):
        rows = db.execute(text(f"SELECT row_to_json({table})::text FROM {table}")).scalars()  # noqa: S608
        assert all("Fatima" not in row and "500000010" not in row for row in rows)


def test_transcript_is_deleted_with_its_case(world, vendor, db):
    case_id = called(world)
    vendor(case_id, **VERIFIED, transcript="Hello")
    db.delete(db.get(Case, case_id))
    db.commit()
    assert db.scalar(select(Transcript)) is None


def test_result_for_another_case_with_the_same_number(world, vendor):
    """The case decides, not the number alone (plan, D23)."""
    first, second = called(world), world.add("10")
    world.work()
    assert vendor(first, case_id=f"CPV-{second}", **VERIFIED).status_code == 404
    assert world.status(first)[0] == "BOT_CALL_IN_PROGRESS"


def test_vendor_id_is_ignored(world, vendor):
    """The calling system's own id field is the call list's (plan, D23)."""
    case_id = called(world)
    assert vendor(case_id, id="whatever", **VERIFIED).status_code == 200
    assert world.status(case_id)[0] == "CPV_SUCCESS"
