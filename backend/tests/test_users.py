import threading

import pytest
from sqlalchemy import select

from app import manage
from app.core.database import get_session_factory
from app.models import AuditEntry, Role, User
from app.services import users
from tests.helpers import add_process, add_user, fresh, login, sign_in, state

URL = "/api/app/users"


@pytest.fixture
def admin(client, db):
    admin = add_user(db, "admin@example.com", Role.ADMIN)
    sign_in(client, admin)
    return admin


def form(**values):
    return {"name": "QA Manager", "email": "qa@example.com", "role": "USER", "access": []} | values


def new_password(client):
    return client.post(f"{URL}/temporary-password").json()["temporary_password"]


def find(db, email):
    db.rollback()
    return db.scalar(select(User).where(User.email == email))


def changes(db, user, action):
    query = select(AuditEntry).where(
        AuditEntry.entity_id == str(user.id), AuditEntry.action == action
    )
    entries = db.scalars(query.order_by(AuditEntry.id))
    return [(e.field, e.old_value, e.new_value) for e in entries]


def test_normal_user_cannot_use_any_admin_function(client, db):
    user = add_user(db)
    sign_in(client, user)
    other = add_user(db, "other@example.com")
    calls = [
        ("GET", URL),
        ("POST", URL),
        ("POST", f"{URL}/temporary-password"),
        ("PUT", f"{URL}/{user.id}"),
        *(
            ("POST", f"{URL}/{other.id}/{action}")
            for action in ("disable", "enable", "reset-password", "reset-mfa")
        ),
    ]
    for method, url in calls:
        assert client.request(method, url, json=form(role="ADMIN")).status_code == 403, url


def test_admin_creates_a_user_who_can_sign_in(client, db, admin):
    enbd, rak = add_process(db, "ENBD"), add_process(db, "RAK")
    password = new_password(client)
    access = [
        {"process_id": enbd.id},
        {"process_id": rak.id, "can_view_masked": True},
    ]
    body = form(email="QA@Example.com", access=access, temporary_password=password)
    assert client.post(URL, json=body).status_code == 204

    page = client.get(URL).json()
    assert [p["name"] for p in page["processes"]] == ["ENBD", "RAK"]
    listed = next(u for u in page["users"] if u["email"] == "qa@example.com")
    assert [(a["process_name"], a["can_view_masked"]) for a in listed["access"]] == [
        ("ENBD", False),
        ("RAK", True),
    ]
    assert not listed["mfa_enabled"]
    assert "password" not in client.get(URL).text

    user = find(db, "qa@example.com")
    assert changes(db, user, "USER_CREATED") == [
        ("Name", None, "QA Manager"),
        ("Email", None, "qa@example.com"),
        ("Role", None, "USER"),
        ("Access: ENBD", "None", "Masked values"),
        ("Access: RAK", "None", "Full values"),
    ]
    assert login(client, user, password).json()["next_step"] == "NEW_PASSWORD"


def test_temporary_password_expires_after_7_days(client, db, admin, moving_clock):
    password = new_password(client)
    client.post(URL, json=form(temporary_password=password))
    moving_clock.move(days=7, minutes=1)
    reply = login(client, find(db, "qa@example.com"), password)
    assert "expired" in reply.json()["detail"]


def test_temporary_passwords_are_long_and_different():
    passwords = {users.new_temporary_password() for _ in range(50)}
    assert len(passwords) == 50
    assert all(len(password) == 19 for password in passwords)


@pytest.mark.parametrize(
    "bad", [{"name": "  "}, {"email": "no"}, {"role": "BOSS"}, {"temporary_password": "short"}]
)
def test_invalid_form_is_refused(client, db, admin, bad):
    body = form(temporary_password="long enough password") | bad
    assert client.post(URL, json=body).status_code == 422


def test_email_must_be_unique(client, db, admin):
    user = add_user(db)
    body = form(email="ADMIN@example.com", temporary_password="long enough password")
    for reply in (client.post(URL, json=body), client.put(f"{URL}/{user.id}", json=body)):
        assert (reply.status_code, reply.json()["detail"]) == (400, users.EMAIL_IN_USE)


def test_editing_records_only_what_changed(client, db, admin):
    enbd, rak, fab = (add_process(db, name) for name in ("ENBD", "RAK", "FAB"))
    user = add_user(db, full_name="QA Manager", access=[(enbd, False), (rak, True)])
    access = [{"process_id": enbd.id, "can_view_masked": True}, {"process_id": fab.id}]
    body = form(email=user.email, description="Cards team", access=access)
    for _ in range(2):  # The second time nothing changes, so nothing is recorded.
        assert client.put(f"{URL}/{user.id}", json=body).status_code == 204
    assert changes(db, user, "USER_CHANGED") == [
        ("Description", "", "Cards team"),
        ("Access: ENBD", "Masked values", "Full values"),
        ("Access: FAB", "None", "Masked values"),
        ("Access: RAK", "Full values", "None"),
    ]


def test_becoming_admin_removes_process_rows(client, db, admin):
    user = add_user(db, access=[(add_process(db), True)])
    client.put(f"{URL}/{user.id}", json=form(email=user.email, role="ADMIN"))
    saved = fresh(db, user)
    assert (saved.role, saved.access) == ("ADMIN", [])


def test_unknown_process_or_user_is_refused(client, db, admin):
    user = add_user(db)
    body = form(access=[{"process_id": 0}])
    assert client.put(f"{URL}/{user.id}", json=body).status_code == 400
    assert client.put(f"{URL}/0", json=form()).status_code == 400


def test_disabling_signs_the_user_out_at_once(client, db, admin):
    user = add_user(db)
    other = type(client)(client.app, base_url="https://testserver", headers=client.headers)
    sign_in(other, user)
    assert client.post(f"{URL}/{user.id}/disable").status_code == 204
    assert state(other)["next_step"] == "LOGIN"
    assert login(other, user).status_code == 400
    client.post(f"{URL}/{user.id}/enable")
    assert login(other, user).status_code == 200


def test_password_reset_keeps_the_authenticator(client, db, admin):
    user = add_user(db)
    password = client.post(f"{URL}/{user.id}/reset-password").json()["temporary_password"]
    assert login(client, user).status_code == 400
    assert login(client, user, password).json()["next_step"] == "MFA"


def test_mfa_reset_is_logged_and_asks_for_a_new_device(client, db, admin):
    user = add_user(db)
    assert client.post(f"{URL}/{user.id}/reset-mfa").status_code == 204
    assert changes(db, user, "MFA_RESET") == [(None, None, None)]
    assert login(client, user).json()["next_step"] == "MFA_SETUP"


def test_admin_cannot_lock_themselves_out(client, db, admin):
    for action in ("disable", "reset-mfa", "reset-password"):
        assert client.post(f"{URL}/{admin.id}/{action}").status_code == 400
    assert client.put(f"{URL}/{admin.id}", json=form(email=admin.email)).status_code == 400


def test_two_admins_cannot_disable_each_other_at_the_same_time(db):
    pair = [add_user(db, f"admin{n}@example.com", Role.ADMIN).id for n in (1, 2)]
    start = threading.Barrier(2)
    refused = []

    def disable(me, other):
        with get_session_factory()() as session:
            admin = session.get_one(User, me)
            start.wait()
            try:
                users.set_active(session, admin, other, False, None)
            except users.UserError as error:
                refused.append(str(error))

    threads = [threading.Thread(target=disable, args=ids) for ids in (pair, pair[::-1])]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(refused) == 1
    db.rollback()
    assert len(db.scalars(select(User).where(User.is_active)).all()) == 1


def answer(monkeypatch, *replies):
    replies = iter(replies)
    monkeypatch.setattr("builtins.input", lambda _: next(replies))


def test_first_admin_is_created_on_the_server(client, db, monkeypatch, capsys):
    answer(monkeypatch, "IT Lead", "it@example.com")
    assert manage.main(["create-admin"]) == 0
    password = capsys.readouterr().out.split("7 days): ")[1].split()[0]
    user = find(db, "it@example.com")
    assert user.role == "ADMIN"
    assert login(client, user, password).json()["next_step"] == "NEW_PASSWORD"
    entry = db.scalar(select(AuditEntry).where(AuditEntry.entity_id == str(user.id)))
    assert entry.actor_type == "SERVER_COMMAND"


def test_locked_out_admin_is_recovered_on_the_server(client, db, monkeypatch, capsys):
    user = add_user(db, "admin@example.com", Role.ADMIN, is_active=False)
    answer(monkeypatch, user.email)
    assert manage.main(["recover-admin"]) == 0
    password = capsys.readouterr().out.split("7 days): ")[1].split()[0]
    assert login(client, user, password).json()["next_step"] == "NEW_PASSWORD"
    assert changes(db, user, "MFA_RESET")


def test_server_command_explains_problems(db, monkeypatch, capsys):
    add_user(db)
    answer(monkeypatch, "user@example.com", "IT", "not-an-email")
    assert manage.main(["recover-admin"]) == 1
    assert manage.main(["create-admin"]) == 1
    assert manage.main([]) == 2
    assert "no Admin with this email" in capsys.readouterr().out
