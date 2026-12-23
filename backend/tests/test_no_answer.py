"""Calls nobody answers: the vendor does not see them, so no result comes.

Plan v2.7: section 0.6, D32, D33, A27 to A30.
"""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.settings import Settings
from app.models import Alert, BotCallAttempt, CaseStatus, EmailAttempt, EmailState
from app.services import alerts
from app.services.audit import SERVER_COMMAND
from app.services.case_history import describe
from app.workflow.status import move
from tests.test_case_screens import act as act  # noqa: PLC0414
from tests.test_case_screens import people as people  # noqa: PLC0414
from tests.test_results import VERIFIED, called, vendor  # noqa: F401 (a fixture)
from tests.world import log_of


def calls():
    return len(log_of("bot_call"))


def titles(world, case_id):
    return [describe(event)[0] for event in world.case(case_id).events]


def not_answered(world, ending="10"):
    """A case whose first call got no result in time. Also returns when it was called."""
    case_id = called(world, ending)
    at = clock.now().isoformat()
    world.clock.move(minutes=15, seconds=1)
    world.work()
    assert world.status(case_id)[0] == "CPV_CALL_FAILED"
    return case_id, at


# --- The assumption --------------------------------------------------------------------------


def test_no_result_is_retried_then_emailed(world):
    case_id = called(world)
    world.clock.move(minutes=14)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    world.clock.move(minutes=1, seconds=1)
    world.work()
    for made in (1, 2):
        assert (world.status(case_id)[0], calls()) == ("CPV_CALL_FAILED", made)
        # The gap counts from the moment we stopped waiting.
        world.clock.move(minutes=59)
        world.work()
        assert calls() == made
        world.clock.move(minutes=2)
        world.work()
        assert calls() == made + 1
        world.clock.move(minutes=15, seconds=1)
        world.work()
    assert (world.status(case_id)[0], calls()) == ("EMAIL_CPV_QUEUED", 3)
    assert world.attempts(case_id) == ["ASSUMED"] * 3
    history = titles(world, case_id)
    assert "Bot call attempt 1 — Call Not Success" in history
    assert history[-1] == "Bot call attempt 3 — Call Not Success, Email CPV queued"


def test_the_number_and_the_slot_are_free_again(world, configure):
    configure(max_calls_per_process=1)
    first, second = world.add("10"), world.add("11")
    world.work()
    assert world.status(second)[0] == "BOT_CALL_QUEUED"
    world.clock.move(minutes=15, seconds=1)
    world.work()
    world.clock.move(seconds=16)
    world.work()
    assert world.status(first)[0] == "CPV_CALL_FAILED"
    assert world.status(second)[0] == "BOT_CALL_IN_PROGRESS"


def test_an_unclear_request_is_never_repeated(world):
    """19: no answer to our request, but the customer is called."""
    case_id = world.add("19")
    world.work()
    world.clock.move(hours=3)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "BOT_UNCERTAIN")
    assert calls() == 1


def test_switched_off_for_phase_2(world, configure):
    configure(bot_no_answer_minutes=0)
    case_id = called(world)
    world.clock.move(minutes=59)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    world.clock.move(minutes=2)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "BOT_NO_RESULT")


def test_defaults_match_the_plan():
    fields = Settings.model_fields
    assert fields["bot_no_answer_minutes"].default == 15
    assert fields["bot_no_answer_limit"].default == 30


# --- Late results ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "status"),
    [
        (VERIFIED, "CPV_SUCCESS"),
        ({"disposition": "Verification Failed", "failure_reason": "No"}, "MANUAL_REVIEW"),
        ({"disposition": "Call Back", "callback_at": "2030-01-02T17:00"}, "CALLBACK_SCHEDULED"),
        ({"disposition": "Something new"}, "TECH_ERROR"),
    ],
)
def test_late_result_stops_the_next_call(world, vendor, result, status):  # noqa: F811
    case_id, at = not_answered(world)
    assert vendor(case_id, called_at=at, **result).status_code == 200
    assert world.status(case_id)[0] == status
    assert world.attempts(case_id) == ["DONE"]
    world.clock.move(minutes=70)
    world.work()
    assert (world.status(case_id)[0], calls()) == (status, 1)
    assert vendor(case_id, called_at=at, **result).status_code == 409


def test_late_not_success_changes_nothing(world, vendor):  # noqa: F811
    case_id, at = not_answered(world)
    planned = world.case(case_id).next_action_at
    vendor(case_id, called_at=at, disposition="Call Not Success")
    assert world.status(case_id)[0] == "CPV_CALL_FAILED"
    assert world.case(case_id).next_action_at == planned
    assert titles(world, case_id)[-1].endswith("result arrived late: Call Not Success")


def test_late_result_while_the_retry_waits_in_the_queue(world, vendor, db):  # noqa: F811
    case_id, at = not_answered(world)
    case = world.case(case_id)
    move(case, CaseStatus.BOT_CALL_QUEUED, SERVER_COMMAND)
    case.next_action_at = clock.now()
    db.commit()
    vendor(case_id, called_at=at, **VERIFIED)
    world.work()
    assert (world.status(case_id)[0], calls()) == ("CPV_SUCCESS", 1)


def test_late_result_never_ends_a_newer_call(world, vendor):  # noqa: F811
    case_id, at = not_answered(world)
    world.clock.move(minutes=61)
    world.work()
    assert calls() == 2
    assert vendor(case_id, called_at=at, **VERIFIED).status_code == 200
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    assert titles(world, case_id)[-1].endswith("result arrived late: customer verified")


@pytest.mark.parametrize("email", [None, EmailState.SENDING])
def test_late_result_before_and_after_the_email(world, vendor, db, email):  # noqa: F811
    world.process.retry_count = 0
    db.commit()
    case_id = called(world)
    at = clock.now().isoformat()
    world.clock.move(minutes=15, seconds=1)
    world.work()
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    if email:
        db.add(
            EmailAttempt(
                case_id=case_id,
                round_no=1,
                email="omar@example.com",
                state=email,
                requested_at=clock.now(),
            )
        )
        db.commit()
    vendor(case_id, called_at=at, **VERIFIED)
    assert world.status(case_id)[0] == ("EMAIL_CPV_QUEUED" if email else "CPV_SUCCESS")


def test_late_second_callback_on_the_extra_call_stays_email(world, vendor, db):  # noqa: F811
    world.process.retry_count = 0
    db.commit()
    case_id = called(world)
    soon = (clock.now() + timedelta(minutes=5)).isoformat()
    vendor(case_id, disposition="Call Back", callback_at=soon)
    world.clock.move(minutes=6)
    world.work()
    at = clock.now().isoformat()
    world.clock.move(minutes=15, seconds=1)
    world.work()
    assert (world.status(case_id)[0], calls()) == ("EMAIL_CPV_QUEUED", 2)
    later = (clock.now() + timedelta(hours=1)).isoformat()
    vendor(case_id, called_at=at, disposition="Call Back", callback_at=later)
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"


# --- Protection against missing results ------------------------------------------------------


def test_too_many_without_a_result_become_tech_errors(world, db, vendor, configure):  # noqa: F811
    configure(bot_no_answer_limit=2)
    # Two calls that nobody answered, and then the results themselves are missing.
    not_answered(world, "10")
    not_answered(world, "11")
    third = called(world, "12")
    world.clock.move(minutes=15, seconds=1)
    world.work()
    assert world.status(third) == ("TECH_ERROR", "BOT_NO_RESULT")
    alerts.check(db)
    assert db.scalar(select(Alert.api)) == "BOT"
    # One result is enough to trust the assumption again.
    vendor(called(world, "13"), **VERIFIED)
    not_answered(world, "14")


def test_another_process_does_not_count(world, configure):
    configure(bot_no_answer_limit=1)
    world.add_process("RAK")
    case_id = world.add("12", process="RAK")
    world.work()
    world.clock.move(minutes=15, seconds=1)
    world.work()
    assert world.status(case_id)[0] == "CPV_CALL_FAILED"
    not_answered(world, "10")


# --- Screens ---------------------------------------------------------------------------------


def test_words_on_screen_and_in_the_report(world, act, db):  # noqa: F811
    case_id, _ = not_answered(world)
    admin = act("admin")
    [line] = admin.get(f"/api/app/cases/{case_id}").json()["calls"]["lines"]
    assert (line["tag"], line["tone"]) == ("Call Not Success", "warning")
    page = admin.post("/api/app/reports/cpv", json={}).json()
    [row] = page["lines"]
    assert (row["call"], row["disposition"]) == ("Call Not Success", "Call Not Success")
    assert row["attempts"][0]["result"] == "Call Not Success"
    assert page["summary"]["not_successful"] == 1
    # Still known: no result came.
    attempt = db.scalar(select(BotCallAttempt))
    assert (attempt.state, attempt.result_at, attempt.disposition) == ("ASSUMED", None, None)
