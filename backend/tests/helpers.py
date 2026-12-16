import pyotp
from sqlalchemy import select

from app.core import clock
from app.core.passwords import hash_password
from app.models import Process, Role, User, UserProcessAccess

PASSWORD = "correct horse battery"
# Hashing is slow on purpose, so it is done once for all tests.
_HASH = hash_password(PASSWORD)


def add_process(db, name="ENBD"):
    process = Process(name=name)
    db.add(process)
    db.commit()
    return process


def add_user(db, email="user@example.com", role=Role.USER, access=(), **values):
    """A user who has finished setup. `access` is a list of (process, can_view_masked)."""
    defaults = {
        "full_name": email.split("@")[0].title(),
        "password_hash": _HASH,
        "must_change_password": False,
        "mfa_secret": pyotp.random_base32(),
        "mfa_enabled": True,
    }
    user = User(email=email, role=role, **(defaults | values))
    user.access = [UserProcessAccess(process_id=p.id, can_view_masked=m) for p, m in access]
    db.add(user)
    db.commit()
    return user


def fresh(db, user):
    db.rollback()
    query = select(User).where(User.id == user.id).execution_options(populate_existing=True)
    return db.scalar(query)


def code_for(secret, slots=0):
    return pyotp.TOTP(secret).at(clock.now(), counter_offset=slots)


def login(client, user, password=PASSWORD):
    body = {"email": user.email, "password": password}
    return client.post("/api/app/auth/login", json=body)


def sign_in(client, user):
    assert login(client, user).json()["next_step"] == "MFA"
    reply = client.post("/api/app/auth/mfa", json={"code": code_for(user.mfa_secret)})
    assert reply.json()["next_step"] == "DONE", reply.text


def state(client, **options):
    return client.get("/api/app/auth/state", **options).json()
