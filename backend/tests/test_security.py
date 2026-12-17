"""Goes through every address of the program, so a new one can never be forgotten."""

import pytest

from app.main import app
from app.models import Role
from tests.helpers import add_user, login, sign_in

SCREENS = "/api/app"
# The only addresses without a check of the person. They have their own key, or show nothing.
PUBLIC = {
    "GET /health",
    "POST /api/v1/cases",
    "POST /api/v1/callbacks/bot",
}
SIGNING_IN = {
    "GET /api/app/auth/state",
    "POST /api/app/auth/login",
    "POST /api/app/auth/logout",
}
# For everybody who signed in, limited to their own processes. All others are for Admins only.
EVERYBODY = {
    "POST /api/app/auth/mfa",
    "POST /api/app/auth/mfa-setup",
    "POST /api/app/auth/mfa-setup/confirm",
    "POST /api/app/auth/new-password",
    "GET /api/app/cases/overview",
    "GET /api/app/cases/masters/{master_id}",
    "POST /api/app/cases/search",
    "GET /api/app/cases/{case_id}",
    "POST /api/app/cases/{case_id}/reinitiate",
    "GET /api/app/dashboard",
    "GET /api/app/dashboard/export",
    "POST /api/app/reports/cpv",
    "GET /api/app/reports/cpv/choices",
    "POST /api/app/reports/cpv/export",
}


def addresses():
    found = set()

    def walk(routes, prefix=""):
        for route in routes:
            if hasattr(route, "methods"):
                found.update(f"{method} {prefix}{route.path}" for method in route.methods)
            elif hasattr(route, "original_router"):
                # Newer versions of FastAPI keep the included routers apart.
                walk(route.original_router.routes, prefix + route.include_context.prefix)

    walk(app.routes)
    return found


ALL = addresses()


def ask(client, address, **options):
    method, path = address.split(" ")
    for name in ("master_id", "case_id", "process_id", "user_id", "api"):
        path = path.replace(f"{{{name}}}", "1")
    assert "{" not in path, f"Add a value for {path}"
    body = {} if method in ("POST", "PUT", "PATCH") else None
    return client.request(method, path, json=body, **options)


def test_every_address_is_known():
    assert len(ALL) > 25
    assert PUBLIC | SIGNING_IN | EVERYBODY <= ALL
    assert {address for address in ALL if SCREENS not in address} == PUBLIC


@pytest.mark.parametrize("address", sorted(ALL - PUBLIC - SIGNING_IN))
def test_nothing_works_without_signing_in(client, db, address):
    assert ask(client, address).status_code == 401
    # Also not after the password alone.
    login(client, add_user(db))
    if "/auth/" not in address:
        assert ask(client, address).status_code == 401


@pytest.mark.parametrize("address", sorted(ALL - PUBLIC))
def test_other_websites_cannot_use_a_session(client, db, address):
    sign_in(client, add_user(db, role=Role.ADMIN))
    assert ask(client, address, headers={"X-Requested-With": ""}).status_code == 403


@pytest.mark.parametrize("address", sorted(ALL - PUBLIC - SIGNING_IN - EVERYBODY))
def test_admin_functions_are_refused_to_users(client, db, address):
    sign_in(client, add_user(db))
    assert ask(client, address).status_code == 403


def test_public_addresses_need_their_key(client, db):
    for address in PUBLIC - {"GET /health"}:
        assert ask(client, address).status_code == 401
        assert ask(client, address, headers={"X-API-Key": "wrong"}).status_code == 401


def test_documentation_is_not_online(client):
    for path in ("/docs", "/redoc", "/openapi.json", "/api/docs", "/api/openapi.json"):
        assert client.get(path).status_code == 404
