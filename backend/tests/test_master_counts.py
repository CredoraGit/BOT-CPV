"""The CPV Master list: total, verified and pending of the cases received in the chosen days."""

import pytest

from tests.test_case_screens import FAILED
from tests.test_case_screens import act as act  # noqa: PLC0414
from tests.test_case_screens import people as people  # noqa: PLC0414
from tests.test_results import VERIFIED
from tests.test_results import vendor as vendor  # noqa: PLC0414

URL = "/api/app/cpv-masters/counts"
# The world's today is 2 Jan 2030 in Dubai.
TODAY = "2030-01-02"


def counts(client, **dates):
    reply = client.get(URL, params=dates)
    assert reply.status_code == 200, reply.text
    return reply.json()


def received_on(world, case_id, day, hour=8):
    case = world.case(case_id)
    case.inserted_at = case.inserted_at.replace(day=day, hour=hour)
    world.db.commit()


def test_verified_pending_and_today(world, act, vendor):
    verified, review, calling = world.add("10"), world.add("11"), world.add("12")
    world.work()
    vendor(verified, **VERIFIED)
    vendor(review, **FAILED)
    found = counts(act("admin"))
    assert found["masters"] == [
        {"master_id": world.master.id, "total": 3, "verified": 1, "pending": 2, "today": 3}
    ]
    assert found["total"] == 3
    assert calling


def test_email_cpv_sent_is_finished_but_not_verified(world, act, db):
    case_id = world.add()
    case = world.case(case_id)
    case.status = "EMAIL_CPV_SENT"
    db.commit()
    master = counts(act("admin"))["masters"][0]
    assert (master["total"], master["verified"], master["pending"]) == (1, 0, 0)


def test_counts_follow_the_received_days(world, act):
    old, new = world.add("10"), world.add("11")
    received_on(world, old, 1)
    client = act("admin")
    assert counts(client, date_from=TODAY)["masters"][0]["total"] == 1
    assert counts(client, date_to="2030-01-01")["masters"][0]["total"] == 1
    span = counts(client, date_from="2030-01-01", date_to=TODAY)
    assert (span["total"], span["masters"][0]["pending"]) == (2, 2)
    later = counts(client, date_from="2030-01-03")["masters"][0]
    assert (later["total"], later["pending"], later["today"]) == (0, 0, 1)
    assert new


def test_days_are_dubai_days(world, act):
    case_id = world.add()
    # 1 Jan 21:00 UTC is 2 Jan 01:00 in Dubai.
    received_on(world, case_id, 1, hour=21)
    assert counts(act("admin"), date_from=TODAY, date_to=TODAY)["total"] == 1


def test_masters_without_cases_show_zeros(world, act):
    process, master = world.add_process("FAB")
    found = counts(act("admin"))
    fab = next(m for m in found["masters"] if m["master_id"] == master.id)
    assert fab == {"master_id": master.id, "total": 0, "verified": 0, "pending": 0, "today": 0}
    assert process


@pytest.mark.parametrize(
    "dates", [{"date_from": "2030-01-03", "date_to": "2030-01-02"}, {"date_from": "2/1/2030"}]
)
def test_wrong_dates_are_refused(world, act, dates):
    assert act("admin").get(URL, params=dates).status_code == 422


def test_only_admins_see_the_counts(world, act):
    assert act("full").get(URL).status_code == 403


def test_master_list_no_longer_has_the_old_figures(world, act):
    master = act("admin").get("/api/app/cpv-masters").json()["masters"][0]
    assert not {"cases_today", "cases_to_review", "last_case_at"} & set(master)
