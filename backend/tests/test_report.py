"""The CPV report must match the cases, and exports are masked and logged (build step 13)."""

import csv
from datetime import timedelta
from io import BytesIO, StringIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, update

from app.api.app import reports
from app.core import clock
from app.models import AuditEntry, BotCallAttempt, Case, CpvMasterField
from app.services import report
from tests.test_case_screens import FAILED, fix, mask_fields
from tests.test_case_screens import act as act  # noqa: PLC0414
from tests.test_case_screens import people as people  # noqa: PLC0414
from tests.test_email_cpv import mail as mail  # noqa: PLC0414
from tests.test_results import NO_ANSWER, VERIFIED, called
from tests.test_results import vendor as vendor  # noqa: PLC0414

URL = "/api/app/reports/cpv"
BUSY = {"call_outcome": "BUSY", "disposition": "NOT_SUCCESSFUL"}


def show(client, **filters):
    reply = client.post(URL, json=filters)
    assert reply.status_code == 200, reply.text
    return reply.json()


def ids(page):
    return {line["id"] for line in page["lines"]}


def export(client, format_, **filters):
    """The rows of the file as dictionaries."""
    reply = client.post(f"{URL}/export", json={"format": format_, **filters})
    assert reply.status_code == 200, reply.text
    if format_ == "csv":
        assert reply.content.startswith(b"\xef\xbb\xbf")
        return list(csv.DictReader(StringIO(reply.content.decode("utf-8-sig"))))
    rows = load_workbook(BytesIO(reply.content))["CPV report"].iter_rows(values_only=True)
    headings = next(rows)
    return [dict(zip(headings, row, strict=True)) for row in rows]


@pytest.fixture
def cases(world, vendor, mail):
    """One case for most things that can happen."""
    found = {"verified": called(world, "11")}
    vendor(found["verified"], **VERIFIED)
    found["failed"] = called(world, "12")
    vendor(found["failed"], **FAILED)
    found["retry"] = called(world, "13")
    vendor(found["retry"], **NO_ANSWER)
    found["calling"] = called(world, "14")
    found["dnc"] = world.add("01")
    found["no_email"] = world.add("01", email="")
    world.work()
    found["invalid"] = world.add("x")
    found["new"] = world.add("15")
    return found


def test_words_of_every_case(cases, act):
    page = show(act("admin"))
    words = {
        line["id"]: (line["dnc"], line["call"], line["disposition"], line["email"])
        for line in page["lines"]
    }
    assert {name: words[case_id] for name, case_id in cases.items()} == {
        "verified": ("Clear", "Connected", "Verification success", "Not sent"),
        "failed": ("Clear", "Connected", "Verification failed", "Not sent"),
        "retry": ("Clear", "No answer", "Call Not Success", "Not sent"),
        "calling": ("Clear", "Bot calling", None, "Not sent"),
        "dnc": ("DNC hit", "Not called", None, "Sent"),
        "no_email": ("DNC hit", "Not called", None, "Not sent"),
        "invalid": ("Not checked", "Not called", None, "Not sent"),
        "new": ("Not checked", "Queued", None, "Not sent"),
    }
    assert page["summary"] == {
        "cases": 8,
        "verified": 1,
        "failed": 1,
        "not_successful": 1,
        "dnc_hits": 2,
        "emails_sent": 1,
        "tech_errors": 0,
    }
    by_id = {line["id"]: line for line in page["lines"]}
    first, second = by_id[cases["retry"]]["attempts"]
    assert (first["result"], second["result"]) == ("No answer", "Scheduled")
    assert by_id[cases["retry"]]["called_at"] == first["at"]
    assert by_id[cases["dnc"]]["email_sent_at"]
    assert by_id[cases["dnc"]]["called_at"] is None
    # The newest first.
    assert page["lines"][0]["id"] == cases["new"]


def test_filters_and_exports_agree(cases, act):
    client = act("admin")
    everything = show(client)["lines"]
    options = {
        "dnc": report.Dnc,
        "call": report.Call,
        "disposition": report.Disposition,
        "email": report.Email,
    }
    for name, choices in options.items():
        for choice in choices.__args__:
            expected = {line["id"] for line in everything if line[name] == choice}
            page = show(client, **{name: choice})
            assert (ids(page), page["summary"]["cases"]) == (expected, len(expected))
            numbers = {row["Case ID"] for row in export(client, "csv", **{name: choice})}
            assert numbers == {f"CPV-{case_id}" for case_id in expected}
    # Filters work together.
    assert ids(show(client, dnc="DNC hit", email="Sent")) == {cases["dnc"]}
    assert ids(show(client, text=f"CPV-{cases['new']}")) == {cases["new"]}
    assert ids(show(client, text="0500000013")) == {cases["retry"]}
    assert show(client, text="nobody")["lines"] == []
    assert client.post(URL, json={"call": "Nonsense"}).status_code == 422


def test_tech_errors_and_services_that_are_off(world, act, db, configure):
    configure(bot_no_answer_minutes=0)
    case_id = called(world)
    world.clock.move(minutes=61)
    world.work()
    [line] = show(act("admin"))["lines"]
    assert (line["call"], line["disposition"]) == ("No result", "Tech error")
    assert [attempt["result"] for attempt in line["attempts"]] == ["No result"]
    assert show(act("admin"))["summary"]["tech_errors"] == 1

    world.process.dnc_enabled = False
    db.commit()
    other = called(world, "16")
    lines = {line["id"]: line for line in show(act("admin"))["lines"]}
    assert (lines[other]["dnc"], lines[case_id]["dnc"]) == ("Check off", "Clear")


def test_only_the_latest_round_is_shown(world, vendor, act):
    case_id = called(world)
    vendor(case_id, **NO_ANSWER)
    world.clock.move(minutes=61)
    world.work()
    vendor(case_id, **FAILED)
    [line] = show(act("admin"))["lines"]
    assert [attempt["result"] for attempt in line["attempts"]] == ["No answer", "Connected"]
    assert fix(act("admin"), case_id).status_code == 204
    [line] = show(act("admin"))["lines"]
    assert (line["attempts"], line["called_at"], line["disposition"]) == ([], None, None)
    world.work()
    vendor(case_id, **BUSY)
    [line] = show(act("admin"))["lines"]
    assert [attempt["result"] for attempt in line["attempts"]] == ["Busy", "Scheduled"]


def test_attempts_that_did_not_happen_are_left_out(world, vendor, act, db):
    case_id = called(world)
    vendor(case_id, **NO_ANSWER)
    db.execute(update(BotCallAttempt).values(state="NOT_PLACED", call_outcome=None))
    db.commit()
    [line] = show(act("admin"))["lines"]
    assert [attempt["result"] for attempt in line["attempts"]] == ["Scheduled"]
    # A planned call is not a call yet.
    assert (line["call"], line["called_at"]) == ("Not called", None)


def test_rights_and_masking(world, act, db):
    other, _ = world.add_process("RAK")
    mask_fields(world, "Name", "Mobile", "Email", "Card")
    mine, _ = world.add("10"), world.add("11", process="RAK")
    for format_ in ("csv", "xlsx"):
        [row] = export(act("user"), format_)
        assert (row["Case ID"], row["Process"], row["Agent"]) == (f"CPV-{mine}", "ENBD", "A-7")
        assert (row["Mobile"], row["Name"]) == ("•••••• 0010", "•••••• mple")
        assert row["Email"] == "o••••••@example.com"
        assert row["Card"] == "••••••"
        [row] = export(act("full"), format_)
        assert (row["Name"], row["Mobile"]) == ("Omar Example", "0500000010")
    client = act("user")
    text = client.post(URL, json={}).text
    for secret in ("Omar", "0500000010", "Platinum", "omar@"):
        assert secret not in text
    # A hidden value cannot be found by guessing a part of it.
    assert show(client, text="Platinum")["lines"] == []
    assert [choice["process_name"] for choice in client.get(f"{URL}/choices").json()] == ["ENBD"]
    for values in ({"process_id": other.id}, {"master_id": other.masters[0].id}):
        assert client.post(URL, json=values).status_code == 404
        reply = client.post(f"{URL}/export", json={"format": "csv", **values})
        assert reply.status_code == 404
    assert len(show(act("admin"))["lines"]) == 2
    assert show(act("other"))["lines"] == []
    assert export(act("other"), "xlsx") == []
    client.cookies.clear()
    assert client.post(URL, json={}).status_code == 401
    assert client.post(f"{URL}/export", json={"format": "csv"}).status_code == 401


def test_columns(world, act, db):
    other, cards = world.add_process("RAK")
    cards.all_fields.append(
        CpvMasterField(name="Branch", field_type="TEXT", is_masked=False, sort_order=9)
    )
    world.add()
    old = next(field for field in world.master.all_fields if field.name == "Agent")
    old.is_removed = True
    db.commit()
    client = act("admin")
    # Name and mobile have their own columns. Of the others, only the shared ones are shown.
    page = show(client)
    assert page["columns"] == ["Card", "Email"]
    assert page["lines"][0]["values"] == ["Platinum", "omar@example.com"]
    page = show(client, master_id=cards.id)
    assert page["columns"] == ["Name", "Mobile", "Card", "Agent", "Email", "Branch"]
    assert show(client, process_id=other.id)["columns"] == ["Card", "Agent", "Email", "Branch"]
    # Exports have every field, also removed ones.
    [row] = export(client, "csv")
    fields = list(row)[8:14]
    assert fields == ["Name", "Mobile", "Card", "Email", "Agent", "Branch"]
    assert (row["Agent"], row["Branch"]) == ("A-7", "")


def test_pages_and_dates(world, act, db, monkeypatch):
    monkeypatch.setattr(report, "PAGE_SIZE", 2)
    monkeypatch.setattr(report, "CHUNK", 2)
    found = [world.add() for _ in range(5)]
    old = world.add()
    db.execute(
        update(Case).where(Case.id == old).values(inserted_at=clock.now() - timedelta(days=10))
    )
    db.commit()
    client = act("admin")
    pages = [[line["id"] for line in show(client, page=page)["lines"]] for page in range(4)]
    assert pages == [found[:2:-1], found[2:0:-1], found[:1], []]
    assert show(client)["summary"]["cases"] == 5
    assert show(client, range="30d")["summary"]["cases"] == 6
    rows = export(client, "csv", range="30d")
    assert [row["Case ID"] for row in rows] == [f"CPV-{n}" for n in [*reversed(found), old]]
    reply = client.post(URL, json={"range": "custom"})
    assert (reply.status_code, reply.json()["detail"]) == (400, "Choose both dates.")


def test_exports_are_logged(world, vendor, act, db):
    vendor(called(world), **VERIFIED)
    client = act("user")
    [row] = export(client, "xlsx", text="Omar", call="Connected", process_id=world.process.id)
    # Dubai time.
    assert (row["Inserted"].hour, row["Attempt 1 result"]) == (12, "Connected")
    assert row["Call initiated"] == row["Attempt 1 time"]
    db.rollback()
    entry = db.scalars(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).one()
    assert (entry.action, entry.actor_name) == ("REPORT_EXPORTED", "User")
    assert (entry.entity_type, entry.entity_id) == ("cpv_report", "xlsx")
    assert entry.process_id == world.process.id
    # The names of the filters, not what was typed.
    assert entry.details == {"row_count": 1, "filters": ["period", "text", "process_id", "call"]}


def test_too_many_cases_for_one_file(world, act, monkeypatch):
    monkeypatch.setattr(reports, "MAX_EXPORT", 1)
    for _ in range(2):
        world.add()
    reply = act("admin").post(f"{URL}/export", json={"format": "csv"})
    assert reply.status_code == 400
    assert reply.json()["detail"].startswith("2 cases are too many for one file. The limit is 1.")


def test_values_never_become_formulas(world, act, db):
    case_id = world.add()
    case = db.get(Case, case_id)
    danger = '=HYPERLINK("http://example.com","Click")'
    case.field_values = case.field_values | {"Card": danger, "Agent": " @SUM(A1)", "Name": "عمر"}
    db.commit()
    [row] = export(act("admin"), "csv")
    assert (row["Card"], row["Agent"], row["Name"]) == (f"'{danger}", "' @SUM(A1)", "عمر")
    [row] = export(act("admin"), "xlsx")
    assert (row["Card"], row["Name"]) == (danger, "عمر")


def test_words_without_call_outcome(world, vendor, act):
    """Plan v2.4, D18: the vendor sends no outcome before phase 2."""
    callback, not_successful = called(world, "11"), called(world, "12")
    later = (clock.now() + timedelta(hours=2)).isoformat()
    vendor(callback, called_at=None, disposition="Call Back", callback_at=later)
    vendor(not_successful, called_at=None, disposition="Call Not Success")
    page = show(act("admin"))
    words = {line["id"]: (line["call"], line["disposition"]) for line in page["lines"]}
    assert words == {
        callback: ("Call back", "Call back"),
        not_successful: ("Call Not Success", "Call Not Success"),
    }
    attempts = {line["id"]: [a["result"] for a in line["attempts"]] for line in page["lines"]}
    assert attempts[callback] == ["Call back", "Scheduled"]
    assert show(act("admin"), call="Call back")["summary"]["cases"] == 1
