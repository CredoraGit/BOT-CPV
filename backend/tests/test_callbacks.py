"""The bot vendor's own words, results without outcome or time, and customer callbacks.

Plan v2.4: section 2.10 (dispositions), 2.11 (callbacks), D16 to D22, A23 and A24.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.integrations import bot_result
from app.models import BotCallAttempt, CaseStatus
from app.services.audit import SERVER_COMMAND
from app.services.case_history import describe
from app.workflow import recovery
from app.workflow.status import move
from tests.test_results import called, vendor  # noqa: F401 (a fixture)
from tests.world import log_of

ONLY = {"called_at": None}


def later(**delta):
    """A time ahead of the test clock, in Dubai time as the vendor writes it."""
    return (clock.now() + timedelta(**delta)).astimezone(clock.GST).isoformat()


def call_back(vendor, case_id, **delta):  # noqa: F811
    return vendor(case_id, **ONLY, disposition="Call Back", callback_at=later(**delta))


def calls():
    return len(log_of("bot_call"))


# --- The vendor's words ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sent", "saved"),
    [
        ("Verification Success", "SUCCESS"),
        ("verification failed", "FAILED"),
        ("CALL BACK", "CALLBACK"),
        ("Call Not Success", "NOT_SUCCESSFUL"),
        ("Call-Not-Success", "NOT_SUCCESSFUL"),
        ("NOT_SUCCESSFUL", "NOT_SUCCESSFUL"),
        ("SUCCESS", "SUCCESS"),
        ("Verified maybe", None),
    ],
)
def test_vendor_words(sent, saved, moving_clock):
    body = {
        "case_id": "CPV-10001",
        "customer_number": "0500000010",
        "disposition": sent,
        "failure_reason": "Wrong date of birth",
        "callback_at": "2099-01-01T10:00:00",
    }
    result = bot_result.parse(json.dumps(body).encode())
    assert result.disposition == saved
    assert (result.called_at, result.outcome) == (None, None)
    assert (result.callback_at is not None) == (saved == "CALLBACK")


def test_verified_without_outcome_or_time(world, vendor):  # noqa: F811
    case_id = called(world)
    reply = vendor(case_id, **ONLY, disposition="Verification Success")
    assert reply.status_code == 200
    assert world.status(case_id)[0] == "CPV_SUCCESS"


def test_failed_without_outcome(world, vendor, db):  # noqa: F811
    case_id = called(world)
    vendor(case_id, **ONLY, disposition="Verification Failed", failure_reason="Not my card")
    assert world.case(case_id).review_reason == "CPV_FAILED"


def test_call_not_success_is_retried_then_emailed(world, vendor):  # noqa: F811
    case_id = called(world)
    for _ in range(2):
        vendor(case_id, **ONLY, disposition="Call Not Success")
        assert world.status(case_id)[0] == "CPV_CALL_FAILED"
        world.clock.move(minutes=61)
        world.work()
    vendor(case_id, **ONLY, disposition="Call Not Success")
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert calls() == 3
    titles = [describe(e)[0] for e in world.case(case_id).events]
    assert "Bot call attempt 1 — Call Not Success" in titles


@pytest.mark.parametrize(
    ("values", "problem"),
    [
        ({"disposition": "Verification Failed"}, "failure_reason is needed"),
        ({"disposition": "Call Back"}, "callback_at is needed"),
        ({"disposition": "Call Back", "callback_at": "2030-01-02T11:00:00"}, "in the future"),
    ],
)
def test_missing_details_are_refused(world, vendor, values, problem):  # noqa: F811
    case_id = called(world)
    reply = vendor(case_id, **ONLY, **values)
    assert reply.status_code == 422
    assert problem in reply.json()["detail"]
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


def test_unknown_outcome_word_is_a_tech_error(world, vendor):  # noqa: F811
    case_id = called(world)
    vendor(case_id, **ONLY, call_outcome="VOICEMAIL", disposition="Call Not Success")
    assert world.status(case_id) == ("TECH_ERROR", "BOT_UNKNOWN_RESULT")


def test_result_without_time_needs_an_open_call(world, vendor):  # noqa: F811
    case_id = called(world)
    world.clock.move(minutes=61)
    world.work()
    assert vendor(case_id, **ONLY, disposition="Call Not Success").status_code == 404


# --- Callbacks -------------------------------------------------------------------------------


def test_callback_is_made_at_the_time_asked(world, vendor, db):  # noqa: F811
    case_id = called(world)
    assert call_back(vendor, case_id, hours=3).status_code == 200
    case = world.case(case_id)
    assert case.status == "CALLBACK_SCHEDULED"
    attempt = db.scalar(select(BotCallAttempt))
    assert case.next_action_at == attempt.callback_at
    assert describe(case.events[-1])[0] == (
        "Bot call attempt 1 — Call Back requested. Callback scheduled for 2 Jan, 15:00 "
        "at the customer's request (retry 1 of 2)"
    )
    world.clock.move(hours=2, minutes=59)
    world.work()
    assert calls() == 1
    world.clock.move(minutes=1)
    world.work()
    assert calls() == 2
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    last = db.scalar(select(BotCallAttempt).order_by(BotCallAttempt.id.desc()).limit(1))
    assert last.customer_requested
    assert describe(world.case(case_id).events[-1])[0] == (
        "Bot call attempt 2 — calling back at the customer's request"
    )


def test_callback_counts_as_a_retry(world, vendor):  # noqa: F811
    case_id = called(world)
    call_back(vendor, case_id, minutes=10)
    world.clock.move(minutes=10)
    world.work()
    vendor(case_id, **ONLY, disposition="Call Not Success")
    world.clock.move(minutes=61)
    world.work()
    vendor(case_id, **ONLY, disposition="Call Not Success")
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    assert calls() == 3


def test_callback_outside_calling_hours(world, vendor, db):  # noqa: F811
    case_id = called(world)
    # 22:00 on a Wednesday: calling hours end at 18:00.
    call_back(vendor, case_id, hours=10)
    world.clock.move(hours=10)
    world.work()
    assert calls() == 2
    titles = [describe(e)[0] for e in world.case(case_id).events]
    assert titles[-1].endswith("at the customer's request, outside calling hours")


def test_callback_on_a_day_without_calling(world, vendor, db):  # noqa: F811
    world.process.calling_days = [1, 2, 3]
    db.commit()
    case_id = called(world)
    call_back(vendor, case_id, days=1)
    world.clock.move(days=1)
    world.work()
    assert calls() == 2


def test_late_callback_outside_hours_waits_for_opening(world, vendor, configure):  # noqa: F811
    """A23: more than 30 minutes after the time asked, calling hours count again."""
    case_id = called(world)
    call_back(vendor, case_id, hours=10)
    configure(max_calls_per_process=0)
    world.clock.move(hours=10)
    world.work()
    configure(max_calls_per_process=10)
    world.clock.move(minutes=31)
    world.work()
    assert calls() == 1
    assert world.status(case_id)[0] == "BOT_CALL_QUEUED"
    opening = world.case(case_id).next_action_at.astimezone(clock.GST)
    assert (opening.day, opening.hour) == (3, 9)
    world.clock.move(hours=11)
    world.work()
    assert calls() == 2


def test_callback_on_the_last_call_is_still_made(world, vendor):  # noqa: F811
    """D21 and A24: one extra call, and no second extra one."""
    case_id = called(world)
    for _ in range(2):
        vendor(case_id, **ONLY, disposition="Call Not Success")
        world.clock.move(minutes=61)
        world.work()
    call_back(vendor, case_id, hours=1)
    titles = [describe(e)[0] for e in world.case(case_id).events]
    assert titles[-1].endswith("(one extra call, asked on the last call)")
    world.clock.move(hours=1)
    world.work()
    assert calls() == 4
    call_back(vendor, case_id, hours=1)
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    world.clock.move(hours=2)
    world.work()
    assert calls() == 4
    titles = [describe(e)[0] for e in world.case(case_id).events]
    assert any("asked for another callback after the extra call" in t for t in titles)


def test_extra_call_not_successful_goes_to_email(world, vendor, db):  # noqa: F811
    world.process.retry_count = 0
    db.commit()
    case_id = called(world)
    call_back(vendor, case_id, hours=1)
    world.clock.move(hours=1)
    world.work()
    assert calls() == 2
    vendor(case_id, **ONLY, disposition="Call Not Success")
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"


def test_callback_to_a_number_now_on_dnc_is_not_made(world, vendor):  # noqa: F811
    case_id = called(world, "08")
    call_back(vendor, case_id, hours=1)
    world.clock.move(hours=1)
    world.work()
    assert world.status(case_id)[0] in ("EMAIL_CPV_QUEUED", "EMAIL_CPV_SENT", "MANUAL_REVIEW")
    assert calls() == 1


def test_callback_far_ahead(world, vendor):  # noqa: F811
    case_id = called(world)
    assert call_back(vendor, case_id, days=60).status_code == 200
    assert world.status(case_id)[0] == "CALLBACK_SCHEDULED"


def test_restore_stops_callbacks_and_restart_keeps_the_time(world, vendor, db):  # noqa: F811
    case_id = called(world)
    call_back(vendor, case_id, hours=2)
    db.rollback()
    recovery.stop_after_restore(db, SERVER_COMMAND)
    db.commit()
    assert world.status(case_id) == ("TECH_ERROR", "BOT_RESTORED")
    case = world.case(case_id)
    recovery._restart_one(db, case, SERVER_COMMAND)
    db.commit()
    world.work()
    assert calls() == 1
    world.clock.move(hours=2)
    world.work()
    assert calls() == 2


def test_late_callback_result_is_kept_in_history(world, vendor, configure):  # noqa: F811
    configure(bot_no_answer_minutes=0)
    case_id = called(world)
    world.clock.move(minutes=61)
    world.work()
    assert world.status(case_id) == ("TECH_ERROR", "BOT_NO_RESULT")
    sent = {"called_at": later(minutes=-61), "disposition": "Call Back"}
    assert vendor(case_id, **sent, callback_at=later(hours=1)).status_code == 200
    assert world.status(case_id)[0] == "TECH_ERROR"
    title = describe(world.case(case_id).events[-1])[0]
    assert title == "Bot call attempt 1 — result arrived late: customer asked for a callback"


def test_no_call_before_the_time_asked_after_a_restart(world, vendor, db):  # noqa: F811
    case_id = called(world)
    call_back(vendor, case_id, hours=3)
    case = world.case(case_id)
    case.next_action_at = clock.now()
    move(case, CaseStatus.BOT_CALL_QUEUED, SERVER_COMMAND)
    db.commit()
    world.work()
    assert calls() == 1
    assert world.case(case_id).next_action_at == db.scalar(select(BotCallAttempt.callback_at))


def test_callback_time_written_without_time_zone_is_dubai_time(moving_clock):
    body = {
        "case_id": "CPV-10001",
        "customer_number": "0500000010",
        "disposition": "Call Back",
        "callback_at": "2099-01-01 16:00:00",
    }
    result = bot_result.parse(json.dumps(body).encode())
    assert result.callback_at == datetime(2099, 1, 1, 12, tzinfo=UTC)
