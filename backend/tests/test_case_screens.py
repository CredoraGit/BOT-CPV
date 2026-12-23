"""Cases on screen: rights, masking, search, and correcting a case (plan, sections 2.7 and 2.8)."""

import pytest
from sqlalchemy import select, text, update

from app.core.settings import get_settings
from app.models import AuditEntry, BotCallAttempt, CaseComment, CaseEdit, EmailApi, Role, User
from app.workflow import review
from tests.helpers import add_user, sign_in
from tests.test_email_cpv import REQUEST
from tests.test_results import NO_ANSWER, VERIFIED, called
from tests.test_results import vendor as vendor  # noqa: PLC0414

URL = "/api/app/cases"
FAILED = {"call_outcome": "CONNECTED", "disposition": "FAILED", "failure_reason": "Wrong product"}


def mask_fields(world, *names):
    for field in world.master.all_fields:
        field.is_masked = field.name in names
    world.db.commit()


@pytest.fixture
def people(db, world):
    """An Admin, a User who may see masked values, and one who may not."""
    return {
        "admin": add_user(db, "admin@example.com", Role.ADMIN),
        "full": add_user(db, "full@example.com", access=[(world.process, True)]),
        "user": add_user(db, "user@example.com", access=[(world.process, False)]),
        "other": add_user(db, "other@example.com"),
    }


@pytest.fixture
def act(client, people, db):
    """Signs in as someone and returns the client."""

    def sign(name):
        client.cookies.clear()
        # Each code works once. This lets the same person sign in again right away.
        db.execute(update(User).values(mfa_last_slot=None))
        db.commit()
        sign_in(client, people[name])
        return client

    return sign


def in_review(world, vendor, **values):
    case_id = called(world)
    vendor(case_id, **(FAILED | values))
    return case_id


def find(client, text="", **values):
    reply = client.post(f"{URL}/search", json={"text": text, **values})
    assert reply.status_code == 200, reply.text
    return [case["id"] for case in reply.json()["cases"]]


def fields_of(client, case_id):
    return {field["name"]: field for field in client.get(f"{URL}/{case_id}").json()["fields"]}


def fix(client, case_id, *, round_no=1, comment="Corrected it.", **values):
    body = {"round_no": round_no, "values": values, "comment": comment}
    return client.post(f"{URL}/{case_id}/reinitiate", json=body)


def audit(db, case_id, action):
    db.rollback()
    query = select(AuditEntry).where(
        AuditEntry.entity_id == f"CPV-{case_id}", AuditEntry.action == action
    )
    return db.scalars(query.order_by(AuditEntry.id)).all()


# --- Rights ----------------------------------------------------------------------------------


def test_people_only_see_cases_of_their_processes(world, act, vendor):
    world.add_process("RAK")
    mine, other = in_review(world, vendor), world.add("12", process="RAK")
    client = act("user")
    assert find(client) == [mine]
    assert find(client, f"CPV-{other}") == []
    missing = client.get(f"{URL}/99999999")
    for reply in (client.get(f"{URL}/{other}"), fix(client, other)):
        assert (reply.status_code, reply.json()) == (404, missing.json())
    rak = world.case(other).cpv_master_id
    assert client.get(f"{URL}/masters/{rak}").status_code == 404
    assert client.post(f"{URL}/search", json={"master_id": rak}).status_code == 404
    assert [lane["process_name"] for lane in client.get(f"{URL}/overview").json()["lanes"]] == [
        "ENBD"
    ]

    assert find(act("other")) == []
    assert client.get(f"{URL}/{mine}").status_code == 404
    assert client.get(f"{URL}/overview").json()["lanes"] == []
    assert set(find(act("admin"))) == {mine, other}


def test_signing_in_is_required(client, world):
    case_id = world.add()
    assert client.get(f"{URL}/{case_id}").status_code == 401
    assert client.get(f"{URL}/overview").status_code == 401
    assert client.post(f"{URL}/search", json={}).status_code == 401
    assert fix(client, case_id).status_code == 401


# --- Masking ---------------------------------------------------------------------------------


def test_masking_follows_the_rights(world, act, vendor):
    mask_fields(world, "Name", "Mobile", "Email", "Card")
    words = "Bot: Omar Example, is 0500000010 yours? Platinum card? Write to omar@example.com"
    case_id = in_review(
        world, vendor, failure_reason="Omar Example has no Platinum card", transcript=words
    )
    client = act("user")
    page = client.get(f"{URL}/{case_id}")
    listed = client.post(f"{URL}/search", json={}).text
    for secret in ("Omar", "0500000010", "Platinum", "omar@"):
        assert secret not in page.text
        assert secret not in listed
    shown = {field["name"]: field["value"] for field in page.json()["fields"]}
    assert shown["Mobile"] == "•••••• 0010"
    assert shown["Agent"] == "A-7"
    assert page.json()["transcript"].startswith("Bot: ••••••, is •••••• yours?")

    for name in ("full", "admin"):
        page = act(name).get(f"{URL}/{case_id}").json()
        assert page["transcript"] == words
        assert page["name"] == "Omar Example"
        assert "Platinum" in page["failure_reason"]


def test_masked_fields_are_changed_by_admins_only(world, act, vendor, db):
    mask_fields(world, "Mobile")
    case_id = in_review(world, vendor)
    for name in ("user", "full"):
        client = act(name)
        fields = fields_of(client, case_id)
        assert (fields["Mobile"]["editable"], fields["Card"]["editable"]) == (False, True)
        assert client.get(f"{URL}/{case_id}").json()["needs_admin_for_masked"]
        reply = fix(client, case_id, Mobile="0500000020", Card="Gold")
        assert reply.status_code == 400
        assert "Only an Admin" in reply.json()["detail"]
    assert world.case(case_id).field_values["Card"] == "Platinum"

    client = act("admin")
    assert fields_of(client, case_id)["Mobile"]["editable"]
    assert fix(client, case_id, Mobile="050 000 0020").status_code == 204
    assert world.case(case_id).mobile == "+971500000020"

    page = act("user").get(f"{URL}/{case_id}")
    assert "0500000010" not in page.text
    edit = page.json()["history"][0]["edits"][0]
    assert edit == {"field": "Mobile", "old": "•••••• 0010", "new": "•••••• 0020"}


# --- Search ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "words",
    ["omar", "OMAR exa", "example plat", "0500000010", "+971500000010", "omar@example.com"],
)
def test_search_finds_words_and_whole_values(world, act, words):
    case_id = world.add()
    world.add("12", email="lina@example.org")
    client = act("user")
    found = find(client, words)
    assert case_id in found
    if "0" in words or "@" in words:
        assert found == [case_id]


def test_search_by_case_number_and_status(world, act, vendor):
    failed, waiting = in_review(world, vendor), called(world, "12")
    client = act("user")
    assert find(client, f"cpv-{failed}") == find(client, str(failed)) == [failed]
    assert find(client, filter="review") == [failed]
    assert find(client, filter="progress", master_id=world.master.id) == [waiting]
    assert find(client, filter="success") == []
    assert find(client, "nobody") == find(client, "%") == []


def test_masked_values_are_found_only_when_complete(world, act):
    mask_fields(world, "Name", "Mobile", "Email", "Card")
    case_id = world.add()
    client = act("user")
    assert find(client, "omar") == find(client, "05000000") == []
    assert find(client, "Omar Example") == find(client, "0500000010") == [case_id]
    # Completely hidden on screen, so it must not be confirmed by the search either.
    assert find(client, "Platinum") == []
    assert find(act("full"), "omar plat") == [case_id]
    # Taking the tick away works at once.
    mask_fields(world)
    assert find(act("user"), "omar") == [case_id]


def test_nothing_readable_is_stored_for_the_search(world, db):
    case_id = world.add()
    row = str(db.execute(text("SELECT * FROM cases WHERE id = :id"), {"id": case_id}).one())
    for value in ("Omar", "omar", "0500000010", "Platinum"):
        assert value not in row


def test_long_lists_come_in_pages(world, act, monkeypatch):
    monkeypatch.setattr("app.services.case_view.PAGE_SIZE", 2)
    ids = [world.add() for _ in range(3)]
    client = act("user")
    assert find(client) == [ids[2], ids[1]]
    assert find(client, page=1) == [ids[0]]


# --- Correcting a case -----------------------------------------------------------------------


def test_corrected_case_is_called_again(world, act, vendor, db):
    case_id = in_review(world, vendor)
    client = act("user")
    reply = fix(client, case_id, comment=" Was Gold ", Card="Gold", Name="Omar Example")
    assert reply.status_code == 204, reply.text
    case = world.case(case_id)
    assert (case.status, case.round_no, case.field_values["Card"]) == ("DNC_CHECK", 2, "Gold")
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
    vendor(case_id, **VERIFIED)
    assert world.status(case_id)[0] == "CPV_SUCCESS"

    line = next(line for line in client.get(f"{URL}/{case_id}").json()["history"] if line["edits"])
    assert (line["comment"], line["by"]) == ("Was Gold", "User")
    assert line["edits"] == [{"field": "Card", "old": "Platinum", "new": "Gold"}]
    assert find(client, "gold") == [case_id]
    assert find(client, "platinum") == []

    edited = audit(db, case_id, "CASE_EDITED")
    assert [(e.field, e.old_value, e.new_value) for e in edited] == [("Card", "••••••", "••••••")]
    assert len(audit(db, case_id, "CASE_REINITIATED")) == 1


def test_new_round_has_all_its_calls_again(world, act, vendor, db):
    case_id = in_review(world, vendor)
    assert fix(act("user"), case_id).status_code == 204
    for number in range(1, 4):
        world.work()
        assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"
        vendor(case_id, **NO_ANSWER)
        if number < 3:
            status = act("user").get(f"{URL}/{case_id}").json()["status"]["label"]
            assert status == f"Call failed — retry {number}/2"
        world.clock.move(hours=1, minutes=1)
    assert world.status(case_id)[0] == "EMAIL_CPV_QUEUED"
    attempts = db.execute(select(BotCallAttempt.round_no, BotCallAttempt.attempt_no)).all()
    assert sorted(map(tuple, attempts)) == [(1, 1), (2, 1), (2, 2), (2, 3)]


def test_new_round_may_send_one_new_email(world, act, vendor, db):
    """A number on the DNC list gets the email again, never a call."""
    world.process.email_api = EmailApi(name="Email", raw_request=REQUEST)
    case_id = world.add("01", email="")
    world.work()
    assert world.status(case_id)[0] == "MANUAL_REVIEW"
    client = act("user")
    assert client.get(f"{URL}/{case_id}").json()["status"]["label"] == "No email — review"
    assert "valid email" in fix(client, case_id, Email="omar@").json()["detail"]
    assert fix(client, case_id, Email="omar@example.com").status_code == 204
    world.work()
    assert world.attempts(case_id) == []
    assert world.status(case_id)[0] in ("EMAIL_CPV_SENT", "EMAIL_CPV_QUEUED")


def test_wrong_mobile_number_is_corrected(world, act):
    case_id = world.add("1")
    client = act("user")
    assert client.get(f"{URL}/{case_id}").json()["status"]["label"] == "Invalid data — review"
    assert "UAE mobile" in fix(client, case_id).json()["detail"]
    assert fix(client, case_id, Mobile="0500000010").status_code == 204
    world.work()
    assert world.status(case_id)[0] == "BOT_CALL_IN_PROGRESS"


def test_a_comment_is_needed_and_nothing_is_half_saved(world, act, vendor, db):
    case_id = in_review(world, vendor)
    client = act("user")
    for comment in ("", "  \n "):
        assert fix(client, case_id, comment=comment, Card="Gold").status_code == 400
    assert fix(client, case_id, Nothing="x").status_code == 400
    assert fix(client, case_id, Mobile="12").status_code == 400
    case = world.case(case_id)
    assert (case.status, case.round_no) == ("MANUAL_REVIEW", 1)
    assert case.field_values["Card"] == "Platinum"
    assert db.scalars(select(CaseEdit)).all() == db.scalars(select(CaseComment)).all() == []
    assert audit(db, case_id, "CASE_EDITED") == []


def test_only_the_first_of_two_people_is_accepted(world, act, vendor):
    case_id = in_review(world, vendor)
    assert fix(act("user"), case_id).status_code == 204
    late = fix(act("full"), case_id, Card="Gold")
    assert (late.status_code, "Someone else" in late.json()["detail"]) == (400, True)
    world.work()
    vendor(case_id, **FAILED)
    # In review again, but the page that person has open is of the round before.
    assert fix(act("full"), case_id, Card="Gold").status_code == 400
    assert world.case(case_id).field_values["Card"] == "Platinum"


def test_cases_outside_manual_review_are_read_only(world, act, vendor):
    case_id = called(world)
    client = act("admin")
    assert not any(field["editable"] for field in fields_of(client, case_id).values())
    assert fix(client, case_id, Card="Gold").status_code == 400
    vendor(case_id, **VERIFIED)
    assert fix(client, case_id, Card="Gold").status_code == 400


def test_reinitiating_stops_at_the_limit(world, act, vendor, monkeypatch):
    settings = get_settings().model_copy(update={"max_reinitiations": 1})
    monkeypatch.setattr(review, "get_settings", lambda: settings)
    case_id = in_review(world, vendor)
    client = act("admin")
    assert fix(client, case_id).status_code == 204
    world.work()
    vendor(case_id, **FAILED)
    page = client.get(f"{URL}/{case_id}").json()
    assert "limit" in page["not_allowed_because"]
    assert not any(field["editable"] for field in page["fields"])
    assert "limit" in fix(client, case_id, round_no=2).json()["detail"]


# --- History, views and figures --------------------------------------------------------------


def test_history_in_plain_words(world, act, vendor):
    case_id = in_review(world, vendor)
    lines = act("user").get(f"{URL}/{case_id}").json()["history"]
    assert [(line["title"], line["by"]) for line in lines] == [
        (
            "Bot call attempt 1 — verification failed, moved to manual review",
            "Calling system",
        ),
        ("Bot call attempt 1 — calling", "System"),
        ("DNC check — not on DNC", "System"),
        ("DNC check started", "System"),
        ("Case received", "Power Automate"),
    ]


def test_every_view_is_logged_but_refreshes_are_not(world, act, db):
    case_id = world.add()
    client = act("user")
    client.get(f"{URL}/{case_id}")
    client.get(f"{URL}/{case_id}", headers={"X-Background": "1"})
    entries = audit(db, case_id, "CASE_VIEWED")
    assert [(entry.actor_name, entry.field) for entry in entries] == [("User", None)]


def test_overview_figures(world, act, vendor):
    for result in (VERIFIED, FAILED):
        vendor(called(world), **result)
    called(world, "12")
    client = act("user")
    page = client.get(f"{URL}/overview").json()
    figures = page["lanes"][0]["masters"][0]["figures"]
    assert (figures["received"], figures["verified"]) == (3, 1)
    assert (figures["in_progress"], figures["to_review"], figures["tech_errors"]) == (1, 1, 0)
    # From 09:00 to now, 12:00.
    assert (page["start_hour"], figures["received_per_hour"]) == (9, [0, 0, 0, 3])
    assert figures["verified_per_hour"] == [0, 0, 0, 1]
    assert page["activity"][0]["text"].endswith("· ENBD Cards · Bot calling")

    world.clock.move(days=1)
    figures = act("user").get(f"{URL}/overview").json()["lanes"][0]["masters"][0]["figures"]
    assert (figures["received"], figures["to_review"]) == (0, 1)


# --- Callbacks and the calls of a case (plan v2.4) -------------------------------------------


def test_callback_on_screen(world, act, vendor, db):
    mask_fields(world, "Card")
    case_id = called(world)
    asked = "2030-01-03T16:00:00+04:00"
    vendor(
        case_id,
        called_at=None,
        disposition="Call Back",
        callback_at=asked,
        callback_note="Call after Platinum arrives",
    )
    client = act("user")
    rows = client.post(f"{URL}/search", json={"text": "", "filter": "callback"}).json()["cases"]
    assert [(r["id"], r["status"]["label"]) for r in rows] == [(case_id, "Callback · 3 Jan 16:00")]
    assert rows[0]["status"]["tone"] == "callback"
    shown = client.get(f"{URL}/{case_id}").json()
    assert shown["callback"]["outside_hours"] is False
    # A masked value said by the customer stays hidden.
    assert "Platinum" not in shown["callback"]["note"]
    assert [(line["number"], line["tag"]) for line in shown["calls"]["lines"]] == [
        (1, "Call back"),
        (2, "Planned"),
    ]
    assert shown["calls"]["lines"][0]["result"] == "Customer asked to be called on 3 Jan 16:00"
    assert shown["calls"]["retries"] == "Retries used: 0 of 2"


def test_calls_without_outcome_are_not_successful(world, act, vendor):
    case_id = called(world)
    vendor(case_id, called_at=None, disposition="Call Not Success")
    lines = act("admin").get(f"{URL}/{case_id}").json()["calls"]["lines"]
    assert [(line["tag"], line["result"]) for line in lines] == [
        ("Call Not Success", "Customer not reached or not verified")
    ]
