"""Commands run on the server by IT. Each change is written to the audit log.

docker compose exec api python -m app.manage create-admin
docker compose exec api python -m app.manage recover-admin
docker compose exec api python -m app.manage create-api-key
docker compose exec api python -m app.manage list-api-keys
docker compose exec api python -m app.manage disable-api-key
docker compose exec api python -m app.manage test-alert
"""

import sys
from smtplib import SMTPException

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import GST
from app.core.database import get_session_factory
from app.core.errors import Refused
from app.core.passwords import new_temporary_password
from app.core.settings import get_settings
from app.models import ApiClient, Role, Scope
from app.services import alerts
from app.services.api_clients import create_client, disable_client
from app.services.audit import SERVER_COMMAND
from app.services.users import UserData, UserError, create_user, recover_admin


def _ask_email() -> str:
    try:
        return TypeAdapter(EmailStr).validate_python(input("Email: ").strip())
    except ValidationError:
        raise UserError("That is not a valid email address.") from None


def _ask_list(question: str) -> list[str]:
    return [part.strip() for part in input(question).split(",") if part.strip()]


def _show_password(password: str) -> None:
    print(f"\nTemporary password (shown once, valid for 7 days): {password}")
    print("Sign in with it, choose a new password and link an authenticator app.")


def create_admin(db: Session) -> None:
    name = input("Full name: ").strip()
    if not name:
        raise UserError("A name is required.")
    data = UserData(name, _ask_email(), "", Role.ADMIN)
    password = new_temporary_password()
    create_user(db, SERVER_COMMAND, data, password)
    _show_password(password)


def recover(db: Session) -> None:
    _show_password(recover_admin(db, SERVER_COMMAND, _ask_email()))


def create_api_key(db: Session) -> None:
    name = input("Name (e.g. Power Automate): ").strip()
    purpose = input("What for? 1 = sending cases, 2 = sending call results: ").strip()
    if purpose not in ("1", "2"):
        raise Refused("Type 1 or 2.")
    scope = Scope.CASES if purpose == "1" else Scope.BOT_RESULT
    processes = _ask_list("Processes it may be used for, separated by commas (empty = all): ")
    ips = _ask_list("IP addresses it may call from, separated by commas (empty = any): ")
    key = create_client(db, SERVER_COMMAND, name, scope, processes, ips)
    print(f"\nAPI key (shown once): {key}")
    print("It is sent as the header X-API-Key. Keep it secret.")


def list_api_keys(db: Session) -> None:
    for client in db.scalars(select(ApiClient).order_by(ApiClient.id)):
        used = client.last_used_at
        last = f"last used {used.astimezone(GST):%d %b %Y %H:%M}" if used else "never used"
        state = "active" if client.is_active else "disabled"
        print(f"{client.name} | {client.scope} | {client.key_prefix}... | {state} | {last}")


def disable_api_key(db: Session) -> None:
    disable_client(db, SERVER_COMMAND, input("Name: ").strip())
    print("Disabled. Requests with this key are refused from now on.")


def test_alert(db: Session) -> None:
    if not get_settings().alerts_ready:
        raise Refused("Fill in SMTP_HOST, SMTP_FROM and ALERT_RECIPIENTS in .env first.")
    try:
        alerts.send("[Credora CPV] Test", "This is a test. Alerts about tech errors will arrive.")
    except (OSError, SMTPException) as error:
        raise Refused(f"The mail server did not accept it ({type(error).__name__}).") from None
    print(f"Sent to {', '.join(get_settings().alert_addresses)}.")


COMMANDS = {
    "test-alert": test_alert,
    "create-admin": create_admin,
    "recover-admin": recover,
    "create-api-key": create_api_key,
    "list-api-keys": list_api_keys,
    "disable-api-key": disable_api_key,
}


def main(arguments: list[str]) -> int:
    if len(arguments) != 1 or arguments[0] not in COMMANDS:
        print(__doc__)
        return 2
    try:
        with get_session_factory()() as db:
            COMMANDS[arguments[0]](db)
    except Refused as error:
        print(f"Not done: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
