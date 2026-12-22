"""The richer case list of a CPV Master: every field, dates, aging and the date filter (v2.5)."""

import pytest

from app.models import CpvMasterField, FieldType
from app.services import config
from app.services.config import ConfigError, FieldData, MasterData
from tests.test_case_screens import FAILED, URL, fix, mask_fields
from tests.test_case_screens import act as act  # noqa: PLC0414
from tests.test_case_screens import people as people  # noqa: PLC0414
from tests.test_results import VERIFIED
from tests.test_results import vendor as vendor  # noqa: PLC0414

# The world's today is 2 Jan 2030 in Dubai.
TODAY = "2030-01-02"


def add_booking_field(world, type_="BOOKING_DATE"):
    field = CpvMasterField(name="Booking", field_type=type_, is_masked=False, sort_order=9)
    world.master.all_fields.append(field)
    world.db.commit()


def listed(client, master, **values):
    reply = client.post(f"{URL}/search", json={"master_id": master.id, **values})
    assert reply.status_code == 200, reply.text
    return reply.json()


def row_of(client, master, case_id, **values):
    return next(row for row in listed(client, master, **values)["cases"] if row["id"] == case_id)


def ids(client, master, **values):
    return sorted(row["id"] for row in listed(client, master, **values)["cases"])


def test_every_field_and_the_dates_are_listed(world, act):
    add_booking_field(world)
    case_id = world.add(Booking="2029-12-26")
    page = listed(act("admin"), world.master)
    assert [(c["name"], c["type"]) for c in page["columns"]] == [
        ("Name", "CUSTOMER_NAME"),
        ("Mobile", "MOBILE"),
        ("Card", "TEXT"),
        ("Agent", "TEXT"),
        ("Email", "EMAIL"),
        ("Booking", "BOOKING_DATE"),
    ]
    row = page["cases"][0]
    assert row["id"] == case_id
    assert row["values"] == [
        "Omar Example", "0500000010", "Platinum", "A-7", "omar@example.com", "2029-12-26"
    ]  # fmt: skip
    assert (row["booking"], row["aging"]) == ("valid", {"days": 7, "closed": False})
    assert row["received_at"] <= row["last_activity_at"]


def test_the_list_of_all_masters_has_no_columns(world, act):
    world.add()
    assert listed(act("admin"), world.master)["columns"]
    reply = act("admin").post(f"{URL}/search", json={})
    assert reply.json()["columns"] is None


def test_no_booking_field_means_no_aging(world, act):
    world.add()
    row = listed(act("admin"), world.master)["cases"][0]
    assert (row["booking"], row["aging"]) == ("none", None)


@pytest.mark.parametrize("written", ["26/12/2029", "2029-12-32", "2029-1-5", "26 Dec 2029"])
def test_other_formats_are_not_valid_but_the_case_goes_on(world, act, written):
    add_booking_field(world)
    case_id = world.add(Booking=written)
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    row = listed(act("admin"), world.master)["cases"][0]
    assert (row["booking"], row["aging"], row["values"][-1]) == ("invalid", None, written)


def test_empty_booking_date_is_not_counted(world, act):
    add_booking_field(world)
    world.add(Booking="")
    row = listed(act("admin"), world.master)["cases"][0]
    assert (row["booking"], row["aging"]) == ("none", None)


def test_aging_stops_when_the_case_finished(world, act, vendor):
    add_booking_field(world)
    done = world.add("10", Booking="2029-12-30")
    world.add("11", Booking="2029-12-30")
    world.work()
    vendor(done, **VERIFIED)
    world.clock.move(days=3)
    client = act("admin")
    rows = {row["id"]: row["aging"] for row in listed(client, world.master)["cases"]}
    assert rows[done] == {"days": 3, "closed": True}
    assert rows[done + 1] == {"days": 6, "closed": False}


def test_manual_review_keeps_counting(world, act, vendor):
    add_booking_field(world)
    case_id = world.add(Booking="2030-01-01")
    world.work()
    vendor(case_id, **FAILED)
    assert world.status(case_id)[0] == "MANUAL_REVIEW"
    world.clock.move(days=1)
    assert row_of(act("admin"), world.master, case_id)["aging"] == {"days": 2, "closed": False}


def test_a_booking_date_ahead_counts_as_today(world, act):
    add_booking_field(world)
    world.add(Booking="2030-02-01")
    assert listed(act("admin"), world.master)["cases"][0]["aging"]["days"] == 0


def test_masked_booking_date_still_shows_its_aging(world, act):
    add_booking_field(world)
    mask_fields(world, "Booking")
    world.add(Booking="2029-12-26")
    page = listed(act("user"), world.master)
    assert page["columns"][-1]["masked"] is True
    row = page["cases"][0]
    assert "2029" not in str(row["values"])
    assert row["aging"]["days"] == 7
    assert listed(act("full"), world.master)["columns"][-1]["masked"] is False


def test_last_activity_follows_the_history(world, act, vendor):
    case_id = world.add()
    first = row_of(act("admin"), world.master, case_id)
    world.clock.move(hours=1)
    world.work()
    vendor(case_id, **VERIFIED)
    later = row_of(act("admin"), world.master, case_id)
    assert later["received_at"] == first["received_at"]
    assert later["last_activity_at"] > first["last_activity_at"]


def test_latest_activity_comes_first(world, act):
    older, newer = world.add("10"), world.add("11")
    world.clock.move(minutes=5)
    world.db.rollback()
    case = world.case(older)
    case.last_activity_at = case.last_activity_at.replace(hour=6)
    world.db.commit()
    assert [r["id"] for r in listed(act("admin"), world.master)["cases"]] == [newer, older]


# --- Date filter -----------------------------------------------------------------------------


def test_filter_by_received_and_last_activity(world, act):
    old, new = world.add("10"), world.add("11")
    case = world.case(old)
    case.inserted_at = case.inserted_at.replace(day=1)
    case.last_activity_at = case.last_activity_at.replace(day=1)
    world.db.commit()
    client = act("admin")
    for by in ("received", "last"):
        assert ids(client, world.master, date_by=by, date_from=TODAY) == [new]
        assert ids(client, world.master, date_by=by, date_to="2030-01-01") == [old]
        span = {"date_from": "2030-01-01", "date_to": TODAY}
        assert ids(client, world.master, date_by=by, **span) == [old, new]
        assert ids(client, world.master, date_by=by, date_from="2030-01-03") == []


def test_received_days_are_dubai_days(world, act):
    case_id = world.add()
    case = world.case(case_id)
    # 1 Jan 21:00 UTC is 2 Jan 01:00 in Dubai.
    case.inserted_at = case.inserted_at.replace(day=1, hour=21)
    world.db.commit()
    assert ids(act("admin"), world.master, date_from=TODAY, date_to=TODAY) == [case_id]


def test_filter_by_booking_date(world, act):
    add_booking_field(world)
    early = world.add("10", Booking="2029-12-20")
    late = world.add("11", Booking="2029-12-28")
    world.add("12", Booking="28/12/2029")
    world.add("13")
    client = act("admin")
    by = {"date_by": "booking"}
    assert ids(client, world.master, **by, date_from="2029-12-28") == [late]
    assert ids(client, world.master, **by, date_to="2029-12-20") == [early]
    assert ids(client, world.master, **by, date_from="2029-12-01") == [early, late]
    # Without dates every case is listed, also those without a valid booking date.
    assert len(ids(client, world.master, **by)) == 4


def test_date_filter_works_with_status_and_search(world, act):
    add_booking_field(world)
    first = world.add("10", Booking="2029-12-28")
    world.add("11", Booking="2029-12-28")
    world.add("12", Booking="2029-12-01")
    world.work()
    client = act("admin")
    span = {"date_by": "booking", "date_from": "2029-12-28"}
    assert len(ids(client, world.master, **span, filter="progress")) == 2
    assert ids(client, world.master, **span, text="0500000010") == [first]
    assert ids(client, world.master, **span, filter="success") == []


@pytest.mark.parametrize(
    "body",
    [
        {"date_from": "2030-01-03", "date_to": "2030-01-02"},
        {"date_from": "02/01/2030"},
        {"date_by": "booked"},
    ],
)
def test_wrong_dates_are_refused(world, act, body):
    reply = act("admin").post(f"{URL}/search", json={"master_id": world.master.id, **body})
    assert reply.status_code == 422


# --- Booking date field ----------------------------------------------------------------------


def save(world, db, people, booking_type):
    types = {f.name: FieldType(f.field_type) for f in world.master.fields}
    types["Booking"] = booking_type
    data = MasterData(
        process_id=world.process.id,
        name=world.master.name,
        description="",
        fields=[FieldData(name, type_, False) for name, type_ in types.items()],
        bot_campaign_id=42,
        bot_file_name=" sample (5).csv",
        bot_card_name_field="Card",
        bot_agent_code_field="Agent",
    )
    config.save_master(db, people["admin"], world.master.id, data, None)


def test_setting_the_field_fills_existing_cases(world, act, db, people):
    add_booking_field(world, "TEXT")
    case_id = world.add(Booking="2029-12-26")
    assert world.case(case_id).booking_date is None
    save(world, db, people, FieldType.BOOKING_DATE)
    assert str(world.case(case_id).booking_date) == "2029-12-26"
    assert row_of(act("admin"), world.master, case_id)["aging"]["days"] == 7
    save(world, db, people, FieldType.TEXT)
    assert world.case(case_id).booking_date is None


def test_only_one_booking_date_field(world, db, people):
    add_booking_field(world)
    types = {f.name: FieldType(f.field_type) for f in world.master.fields}
    types["Card"] = FieldType.BOOKING_DATE
    data = MasterData(
        process_id=world.process.id,
        name=world.master.name,
        description="",
        fields=[FieldData(name, type_, False) for name, type_ in types.items()],
    )
    with pytest.raises(ConfigError, match="Only one field can have the type Booking date"):
        config.save_master(db, people["admin"], world.master.id, data, None)


def test_correction_in_manual_review_updates_the_booking_date(world, act, vendor):
    add_booking_field(world)
    case_id = world.add(Booking="26/12/2029")
    world.work()
    vendor(case_id, **FAILED)
    client = act("admin")
    reply = fix(client, case_id, Booking="26-12-2029")
    assert reply.status_code == 400
    assert "YYYY-MM-DD" in reply.json()["detail"]
    reply = fix(client, case_id, Booking="2029-12-26")
    assert reply.status_code == 204, reply.text
    assert str(world.case(case_id).booking_date) == "2029-12-26"
