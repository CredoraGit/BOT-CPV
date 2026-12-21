"""The dashboard must match the cases for every filter (plan, build step 12)."""

from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, select, update

from app.core import clock
from app.models import Api, ApiCall, AuditEntry, Case, DailyStat, DncResult, Role, User
from app.services import daily_stats, dashboard, retention
from app.services.spreadsheet import Spreadsheet
from tests.helpers import add_user, sign_in
from tests.test_case_screens import FAILED
from tests.test_results import NO_ANSWER, VERIFIED, called
from tests.test_results import vendor as vendor  # noqa: PLC0414

URL = "/api/app/dashboard"


@pytest.fixture
def admin(client, db, world):
    user = add_user(db, "admin@example.com", Role.ADMIN)

    def again():
        """Sessions end when the clock is moved far ahead."""
        client.cookies.clear()
        db.execute(update(User).values(mfa_last_slot=None))
        db.commit()
        sign_in(client, user)

    again()
    client.again = again
    return client


def show(client, **params):
    reply = client.get(URL, params=params)
    assert reply.status_code == 200, reply.text
    return reply.json()


def totals(page):
    """Figure -> number, without the zeros."""
    sums = {name: 0 for name in dashboard.FIGURES}
    for row in page["rows"]:
        for name, numbers in row["figures"].items():
            assert len(numbers) == len(page["moments"])
            sums[name] += sum(numbers)
    assert sums["received"] == sum(sums[group] for group in dashboard.GROUPS)
    return {name: number for name, number in sums.items() if number}


def put(world, status="CPV_SUCCESS", *, days_ago=0, process="ENBD", **values):
    """A case in a given status, received some days ago."""
    case_id = world.add(process=process)
    if status == "MANUAL_REVIEW":
        values = {"review_reason": "CPV_FAILED"} | values
    if status == "TECH_ERROR":
        values = {"failure_reason": "BOT_REFUSED"} | values
    world.db.execute(
        update(Case)
        .where(Case.id == case_id)
        .values(
            status=status,
            inserted_at=clock.now() - timedelta(days=days_ago),
            next_action_at=None,
            **values,
        )
    )
    world.db.commit()
    return case_id


def test_every_status_is_in_one_group():
    statuses = [status for group in dashboard.GROUPS.values() for status in group]
    assert sorted(statuses) == sorted(dashboard.S)


def test_figures_follow_the_cases(world, vendor, admin):
    vendor(called(world, "11"), **VERIFIED, duration_seconds=100)
    vendor(called(world, "12"), **FAILED, duration_seconds=60)
    vendor(called(world, "13"), **NO_ANSWER)
    called(world, "14")
    page = show(admin)
    assert totals(page) == {"received": 4, "verified": 1, "progress": 2, "review": 1}
    # From 09:00 to now, 12:00. All of them came at 12.
    assert (page["by_hour"], page["moments"]) == (True, [9, 10, 11, 12])
    assert page["rows"][0]["figures"]["received"] == [0, 0, 0, 4]
    assert page["calls"] == {
        # Of the three calls with a result. The fourth is still going on.
        "connect_rate": pytest.approx(2 / 3),
        "average_seconds": 80,
        "per_case": 1,
    }
    assert page["retries_queued"] == 1
    bot = next(line for line in page["health"] if line["name"] == "Bot call API")
    assert (bot["state"], bot["text"]) == ("ok", "Healthy · 1 call live")
    assert bot["ticks"][-1] == "ok"


def test_periods(world, admin):
    for days in (0, 1, 6, 7, 29, 30, 60):
        put(world, days_ago=days)
    today = clock.now().astimezone(clock.GST).date()
    assert totals(show(admin))["received"] == 1
    assert totals(show(admin, range="7d"))["received"] == 3
    page = show(admin, range="30d")
    assert totals(page)["received"] == 5
    assert (len(page["moments"]), page["moments"][-1]) == (30, today.isoformat())

    def custom(first, last):
        dates = {
            "start": str(today - timedelta(days=first)),
            "end": str(today - timedelta(days=last)),
        }
        return show(admin, range="custom", **dates)

    assert totals(custom(30, 7))["received"] == 3
    one_day = custom(7, 7)
    assert one_day["by_hour"] is True
    assert totals(one_day) == {"received": 1, "verified": 1}


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        (None, None, "Choose both dates."),
        ("2029-12-20", "2029-12-19", "The first date must not be after the last date."),
        ("2030-01-01", "2030-01-03", "The last date is in the future."),
        ("2028-01-01", "2029-12-31", "Choose at most one year."),
    ],
)
def test_wrong_dates(admin, start, end, message):
    dates = {"start": start, "end": end} if start else {}
    for path in (URL, f"{URL}/export"):
        reply = admin.get(path, params={"range": "custom", **dates})
        assert (reply.status_code, reply.json()["detail"]) == (400, message)


def test_days_begin_at_midnight_in_dubai(world, admin):
    put(world)
    midnight = clock.start_of_today()
    for seconds in (-1, 0):
        moment = midnight + timedelta(seconds=seconds)
        world.db.execute(update(Case).where(Case.id == put(world)).values(inserted_at=moment))
        world.db.commit()
    page = show(admin)
    assert totals(page)["received"] == 2
    # A case before 09:00 makes the chart start earlier.
    assert page["moments"][0] == 0


def test_comparison_with_the_period_before(world, admin):
    put(world)
    put(world, days_ago=1)
    # Later on the same day: today has not come that far yet.
    late = put(world, "MANUAL_REVIEW", days_ago=1)
    world.db.execute(
        update(Case).where(Case.id == late).values(inserted_at=clock.now() - timedelta(hours=22))
    )
    world.db.commit()
    page = show(admin)
    assert (page["previous_received"], page["previous_verified"]) == (1, 1)


def test_process_filter_and_rights(world, client, db):
    other, loans = world.add_process("RAK")
    put(world)
    put(world, "TECH_ERROR", process="RAK", dnc_status=DncResult.LISTED)
    sign_in(client, add_user(db, "admin@example.com", Role.ADMIN))
    page = show(client)
    assert [row["name"] for row in page["rows"]] == ["ENBD", "RAK"]
    assert totals(page) == {"received": 2, "verified": 1, "tech": 1, "dnc": 1}
    page = show(client, process_id=other.id)
    assert [(row["name"], row["master_id"]) for row in page["rows"]] == [("RAK Cards", loans.id)]
    assert totals(page) == {"received": 1, "tech": 1, "dnc": 1}
    assert [(item["kind"], item["count"]) for item in page["attention"]] == [("tech", 1)]
    # The list to choose from stays complete.
    assert len(page["processes"]) == 2

    client.cookies.clear()
    sign_in(client, add_user(db, "user@example.com", access=[(world.process, False)]))
    page = show(client)
    assert totals(page) == {"received": 1, "verified": 1}
    assert [choice["name"] for choice in page["processes"]] == ["ENBD"]
    assert page["attention"] == []
    for path in (URL, f"{URL}/export"):
        assert client.get(path, params={"process_id": other.id}).status_code == 404

    client.cookies.clear()
    sign_in(client, add_user(db, "nobody@example.com"))
    page = show(client)
    assert (page["rows"], page["attention"], page["processes"]) == ([], [], [])
    client.cookies.clear()
    assert client.get(URL).status_code == 401
    assert client.get(f"{URL}/export").status_code == 401


def test_attention(world, admin):
    _, rak = world.add_process("RAK")
    put(world, "MANUAL_REVIEW", days_ago=40)
    for _ in range(2):
        put(world, "MANUAL_REVIEW", process="RAK")
    put(world, "TECH_ERROR")
    world.clock.move(hours=8)
    admin.again()
    world.db.execute(
        update(Case)
        .where(Case.id == put(world, "BOT_CALL_QUEUED"))
        .values(next_action_at=clock.now())
    )
    world.db.commit()
    # 20:00, so the old manual review also counts and the queue waits for tomorrow, Thursday.
    assert show(admin)["attention"] == [
        {
            "kind": "review",
            "count": 3,
            "text": "Waiting for QA · most in RAK Cards",
            "master_id": rak.id,
        },
        {
            "kind": "tech",
            "count": 1,
            "text": "The calling system refused the call · most in ENBD Cards",
            "master_id": world.master.id,
        },
        {
            "kind": "queued",
            "count": 1,
            "text": "Waiting for calling hours · opens Thu 09:00",
            "master_id": None,
        },
    ]


def test_health_shows_failing_services(world, admin, db):
    def log(api, status, count):
        for _ in range(count):
            db.add(
                ApiCall(
                    occurred_at=clock.now() - timedelta(minutes=1),
                    api=api,
                    process_id=world.process.id,
                    endpoint="https://example.com",
                    http_status=status,
                    duration_ms=200,
                    request="",
                    response="",
                )
            )
        db.commit()

    log(Api.DNC_CHECK, 200, 20)
    log(Api.DNC_CHECK, None, 1)
    log(Api.EMAIL_CPV, 200, 8)
    log(Api.EMAIL_CPV, 500, 2)
    log(Api.BOT_CALL, None, 3)
    # Somebody sent us a wrong case. That is not a failure of the connection.
    log(Api.INBOUND_CASE, 422, 5)
    lines = {line["name"]: line for line in show(admin)["health"]}
    states = {name: (line["state"], line["text"]) for name, line in lines.items()}
    assert states == {
        "DNC check API": ("ok", "Healthy"),
        "Bot call API": ("down", "Failing · 3 of 3 failed"),
        "Email CPV API": ("warn", "Degraded · 2 of 10 failed"),
        "Inbound (Power Automate)": ("ok", "No cases yet"),
    }
    assert lines["Email CPV API"]["average_ms"] == 200
    assert lines["Email CPV API"]["ticks"] == ["idle"] * 11 + ["warn"]
    world.clock.move(hours=2)
    admin.again()
    assert {line["state"] for line in show(admin)["health"]} == {"idle"}


# --- Daily totals ----------------------------------------------------------------------------


def test_totals_stay_when_cases_are_deleted(world, vendor, admin, db):
    vendor(called(world, "11"), **VERIFIED, duration_seconds=100)
    vendor(called(world, "12"), **FAILED, duration_seconds=50)
    put(world, "TECH_ERROR", dnc_status=DncResult.LISTED)
    world.clock.move(days=1)
    admin.again()
    put(world)
    daily_stats.save(db)
    db.commit()
    # Today is not finished, so it is not saved.
    assert set(db.scalars(select(DailyStat.day))) == {date(2030, 1, 2)}

    before = show(admin, range="7d")
    db.execute(delete(Case).where(Case.inserted_at < clock.start_of_today()))
    db.commit()
    after = show(admin, range="7d")
    for part in ("rows", "calls", "moments"):
        assert after[part] == before[part]
    assert totals(after) == {"received": 4, "verified": 2, "review": 1, "tech": 1, "dnc": 1}
    assert after["calls"]["average_seconds"] == 75

    # Saving again must not remove the totals of days without cases.
    daily_stats.save(db)
    db.commit()
    assert totals(show(admin, range="7d")) == totals(before)
    # A single deleted day is shown as a day, because the hours are no longer known.
    page = show(admin, range="custom", start="2030-01-02", end="2030-01-02")
    assert (page["by_hour"], page["moments"]) == (False, ["2030-01-02"])
    assert totals(page)["received"] == 3


def test_saved_totals_follow_later_changes(world, db):
    case_id = put(world, "MANUAL_REVIEW")
    world.clock.move(days=1)
    nightly = retention.Nightly()

    def saved():
        db.rollback()
        return db.execute(select(DailyStat.status, DailyStat.reason, DailyStat.cases)).all()

    nightly.check(db)
    assert saved() == [("MANUAL_REVIEW", "CPV_FAILED", 1)]
    db.execute(
        update(Case).where(Case.id == case_id).values(status="CPV_SUCCESS", review_reason=None)
    )
    db.commit()
    # Only once per day.
    nightly.check(db)
    assert saved() == [("MANUAL_REVIEW", "CPV_FAILED", 1)]
    world.clock.move(days=1)
    nightly.check(db)
    assert saved() == [("CPV_SUCCESS", "", 1)]


# --- Export ----------------------------------------------------------------------------------


def test_export_matches_the_screen(world, admin, db):
    put(world)
    put(world, "MANUAL_REVIEW", days_ago=2)
    put(world, "EMAIL_CPV_SENT", days_ago=2, dnc_status=DncResult.LISTED)
    reply = admin.get(f"{URL}/export", params={"range": "7d", "process_id": world.process.id})
    assert reply.status_code == 200
    assert "cpv-dashboard-2029-12-27-to-2030-01-02.xlsx" in reply.headers["content-disposition"]
    book = load_workbook(BytesIO(reply.content))
    assert book.sheetnames == ["Summary", "By CPV Master", "Trend"]
    summary = dict(row for row in book["Summary"].iter_rows(values_only=True))
    assert (summary["Process"], summary["Received"], summary["DNC hits"]) == ("ENBD", 3, 1)
    assert summary["Verified rate"] == pytest.approx(1 / 3)
    rows = list(book["By CPV Master"].iter_rows(min_row=2, values_only=True))
    assert rows == [("ENBD Cards", 3, 1, 0, 1, 1, 0, 1, pytest.approx(1 / 3))]
    trend = list(book["Trend"].iter_rows(min_row=2, values_only=True))
    assert len(trend) == 7
    assert [row[1] for row in trend] == [0, 0, 0, 0, 2, 0, 1]

    db.rollback()
    entry = db.scalars(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).one()
    assert (entry.action, entry.entity_type) == ("REPORT_EXPORTED", "dashboard")
    assert entry.details == {"row_count": 1, "filters": ["period", "process"]}


def test_empty_export(admin):
    book = load_workbook(BytesIO(admin.get(f"{URL}/export").content))
    assert dict(book["Summary"].iter_rows(values_only=True))["Received"] == 0


def test_texts_never_become_formulas():
    book = Spreadsheet()
    texts = ['=HYPERLINK("http://example.com")', "+971500000010", "-1", "@SUM(A1)", "bad\x00text"]
    book.add_sheet("Test", [("=1+1", 10)], [[text] for text in texts])
    cells = [row[0] for row in load_workbook(BytesIO(book.content()))["Test"].iter_rows()]
    assert [cell.value for cell in cells] == ["=1+1", *texts[:4], "badtext"]
    assert {cell.data_type for cell in cells} == {"s"}
    assert all(cell.quotePrefix for cell in cells)


def test_pending_callbacks_need_attention(world, admin):
    first = put(world, "CALLBACK_SCHEDULED")
    put(world, "CALLBACK_SCHEDULED")
    world.db.execute(
        update(Case).where(Case.id == first).values(next_action_at=clock.now() + timedelta(hours=4))
    )
    world.db.commit()
    attention = show(admin)["attention"]
    assert attention == [
        {
            "kind": "callback",
            "count": 2,
            "text": "Customer asked for a later call · next today 16:00",
            "master_id": world.master.id,
        }
    ]
    assert totals(show(admin)) == {"received": 2, "progress": 2}
