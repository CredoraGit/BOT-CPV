import pytest
from sqlalchemy import select, text

from app.core.passwords import hash_password, password_matches
from app.models import AuditEntry, UserSession
from tests.helpers import PASSWORD, add_user, code_for, fresh, login, sign_in, state

NEW = "a much better password 7"


def verify(client, code):
    return client.post("/api/app/auth/mfa", json={"code": code})


def actions(db, user):
    query = select(AuditEntry.action).where(
        ((AuditEntry.entity_type == "user") & (AuditEntry.entity_id == str(user.id)))
        | ((AuditEntry.actor_type == "USER") & (AuditEntry.actor_id == str(user.id)))
    )
    return list(db.scalars(query.order_by(AuditEntry.id)))


def test_password_then_code_signs_in(client, db):
    user = add_user(db)
    assert state(client) == {"next_step": "LOGIN", "user": None}
    sign_in(client, user)
    assert state(client)["user"] == {
        "id": user.id,
        "name": "User",
        "is_admin": False,
        "process_count": 0,
    }
    assert actions(db, user) == ["LOGIN_SUCCEEDED"]


def test_password_alone_gives_no_access(client, db):
    admin = add_user(db, "admin@example.com", "ADMIN")
    assert client.get("/api/app/users").status_code == 401
    login(client, admin)
    assert client.get("/api/app/users").status_code == 401


def test_cookie_is_protected_and_replaced_after_the_code(client, db):
    user = add_user(db)
    reply = login(client, user)
    cookie = reply.headers["set-cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=strict"))
    first = client.cookies["cpv_session"]
    verify(client, code_for(user.mfa_secret))
    assert client.cookies["cpv_session"] != first
    stored = db.scalar(select(UserSession.token_hash))
    assert stored not in (first, client.cookies["cpv_session"])


def test_unknown_email_and_wrong_password_look_the_same(client, db):
    user = add_user(db)
    wrong = login(client, user, "wrong password")
    body = {"email": "nobody@example.com", "password": "wrong password"}
    unknown = client.post("/api/app/auth/login", json=body)
    assert wrong.status_code == unknown.status_code == 400
    assert wrong.json() == unknown.json()


def test_email_ignores_capital_letters(client, db):
    add_user(db)
    body = {"email": " User@Example.COM ", "password": PASSWORD}
    assert client.post("/api/app/auth/login", json=body).json()["next_step"] == "MFA"


def test_account_locks_after_5_wrong_passwords(client, db, moving_clock):
    user = add_user(db)
    for _ in range(5):
        login(client, user, "wrong password")
    assert login(client, user).status_code == 400
    assert actions(db, user)[-2:] == ["ACCOUNT_LOCKED", "LOGIN_FAILED"]
    moving_clock.move(minutes=14)
    assert login(client, user).status_code == 400
    moving_clock.move(minutes=2)
    sign_in(client, user)


def test_signing_in_again_does_not_give_more_guesses_at_the_code(client, db):
    user = add_user(db)
    wrong = "000000" if code_for(user.mfa_secret) != "000000" else "111111"
    for _ in range(5):
        assert login(client, user).status_code == 200
        assert verify(client, wrong).status_code == 400
    assert fresh(db, user).locked_until is not None
    assert login(client, user).status_code == 400
    # The session that was already waiting for a code is ended too.
    assert verify(client, code_for(user.mfa_secret)).status_code == 400
    assert state(client)["next_step"] == "LOGIN"


def test_successful_sign_in_clears_the_failed_count(client, db):
    user = add_user(db)
    for _ in range(4):
        login(client, user, "wrong password")
    sign_in(client, user)
    assert fresh(db, user).failed_logins == 0


def test_code_works_once_only(client, db, moving_clock):
    user = add_user(db)
    code = code_for(user.mfa_secret)
    login(client, user)
    assert verify(client, code).status_code == 200
    login(client, user)
    assert verify(client, code).status_code == 400
    moving_clock.move(seconds=30)
    assert verify(client, code_for(user.mfa_secret)).status_code == 200


@pytest.mark.parametrize(("slots", "accepted"), [(-1, True), (1, True), (-3, False), (3, False)])
def test_small_clock_differences_are_accepted(client, db, slots, accepted):
    user = add_user(db)
    login(client, user)
    reply = verify(client, code_for(user.mfa_secret, slots))
    assert (reply.status_code == 200) == accepted


def test_first_sign_in_sets_password_and_authenticator(client, db):
    user = add_user(db, must_change_password=True, mfa_enabled=False, mfa_secret=None)
    assert login(client, user).json()["next_step"] == "NEW_PASSWORD"
    # Steps cannot be skipped.
    assert client.post("/api/app/auth/mfa-setup").status_code == 400

    def choose(password):
        return client.post("/api/app/auth/new-password", json={"password": password})

    for bad in ("short", "aaaaaaaaaaaaaaa", PASSWORD):
        assert choose(bad).status_code == 400
    assert choose(NEW).json()["next_step"] == "MFA_SETUP"

    setup = client.post("/api/app/auth/mfa-setup").json()
    assert client.post("/api/app/auth/mfa-setup").json() == setup
    assert setup["uri"].startswith("otpauth://totp/")
    raw = db.scalar(text("SELECT mfa_secret FROM users WHERE id = :id"), {"id": user.id})
    assert setup["secret"] not in raw

    confirm = {"code": code_for(setup["secret"])}
    reply = client.post("/api/app/auth/mfa-setup/confirm", json=confirm)
    assert reply.json()["next_step"] == "DONE"
    assert actions(db, user) == ["PASSWORD_CHANGED", "MFA_ENABLED", "LOGIN_SUCCEEDED"]
    saved = fresh(db, user)
    assert password_matches(saved.password_hash, NEW)
    assert (saved.must_change_password, saved.temp_password_expires_at) == (False, None)


def test_existing_authenticator_is_checked_before_the_password_can_be_changed(client, db):
    user = add_user(db, must_change_password=True)
    assert login(client, user).json()["next_step"] == "MFA"
    body = {"password": NEW}
    assert client.post("/api/app/auth/new-password", json=body).status_code == 400
    verify(client, code_for(user.mfa_secret))
    assert client.post("/api/app/auth/new-password", json=body).json()["next_step"] == "DONE"


def test_authenticator_cannot_be_replaced_by_a_signed_in_user(client, db):
    user = add_user(db)
    sign_in(client, user)
    assert client.post("/api/app/auth/mfa-setup").status_code == 400


def test_session_ends_after_15_idle_minutes(client, db, moving_clock):
    sign_in(client, add_user(db))
    for _ in range(3):
        moving_clock.move(minutes=14)
        assert state(client)["next_step"] == "DONE"
    moving_clock.move(minutes=15)
    assert state(client)["next_step"] == "LOGIN"


def test_background_refresh_does_not_keep_a_session_alive(client, db, moving_clock):
    sign_in(client, add_user(db))
    moving_clock.move(minutes=10)
    assert state(client, headers={"X-Background": "1"})["next_step"] == "DONE"
    moving_clock.move(minutes=6)
    assert state(client)["next_step"] == "LOGIN"


def test_session_ends_after_10_hours_even_when_active(client, db, moving_clock):
    sign_in(client, add_user(db))
    for _ in range(59):
        moving_clock.move(minutes=10)
        assert state(client)["next_step"] == "DONE"
    moving_clock.move(minutes=10)
    assert state(client)["next_step"] == "LOGIN"


def test_half_finished_sign_in_ends_after_10_minutes(client, db, moving_clock):
    login(client, add_user(db))
    moving_clock.move(minutes=11)
    assert state(client)["next_step"] == "LOGIN"


def test_sign_out_ends_the_session_on_the_server(client, db):
    user = add_user(db)
    sign_in(client, user)
    token = client.cookies["cpv_session"]
    assert client.post("/api/app/auth/logout").json()["next_step"] == "LOGIN"
    reply = client.get("/api/app/auth/state", headers={"Cookie": f"cpv_session={token}"})
    assert reply.json()["next_step"] == "LOGIN"
    assert actions(db, user)[-1] == "LOGOUT"


def test_request_from_another_website_is_refused(client, db):
    user = add_user(db)
    del client.headers["X-Requested-With"]
    assert login(client, user).status_code == 403


def test_too_many_attempts_from_one_address(client, db):
    user = add_user(db, is_active=False)
    codes = [login(client, user).status_code for _ in range(31)]
    assert codes == [400] * 30 + [429]


def test_error_never_repeats_what_was_typed(client):
    body = {"email": "a@example.com", "password": "x" * 200}
    reply = client.post("/api/app/auth/login", json=body)
    assert reply.status_code == 422
    assert "xxx" not in reply.text


def test_password_is_stored_with_argon2id():
    hashed = hash_password(PASSWORD)
    assert hashed.startswith("$argon2id$")
    assert PASSWORD not in hashed
