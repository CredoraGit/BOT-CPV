"""Commands run on the server by IT. Each use is written to the audit log.

docker compose exec api python -m app.manage create-admin
docker compose exec api python -m app.manage recover-admin
"""

import sys

from pydantic import EmailStr, TypeAdapter, ValidationError

from app.core.database import get_session_factory
from app.core.passwords import new_temporary_password
from app.models import Role
from app.services.audit import SERVER_COMMAND
from app.services.users import UserData, UserError, create_user, recover_admin


def _ask_email() -> str:
    try:
        return TypeAdapter(EmailStr).validate_python(input("Email: ").strip())
    except ValidationError:
        raise UserError("That is not a valid email address.") from None


def main(arguments: list[str]) -> int:
    if arguments not in (["create-admin"], ["recover-admin"]):
        print(__doc__)
        return 2
    try:
        with get_session_factory()() as db:
            if arguments == ["create-admin"]:
                name = input("Full name: ").strip()
                if not name:
                    raise UserError("A name is required.")
                data = UserData(name, _ask_email(), "", Role.ADMIN)
                password = new_temporary_password()
                create_user(db, SERVER_COMMAND, data, password)
            else:
                password = recover_admin(db, SERVER_COMMAND, _ask_email())
    except UserError as error:
        print(f"Not done: {error}")
        return 1
    print(f"\nTemporary password (shown once, valid for 7 days): {password}")
    print("Sign in with it, choose a new password and link an authenticator app.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
