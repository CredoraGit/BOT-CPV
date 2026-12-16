import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 128
# Characters that are easily confused (0/O, 1/l/I) are left out.
_TEMP_CHARACTERS = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"

_hasher = PasswordHasher()  # Argon2id
# Checked when the email is unknown, so the answer takes equally long either way.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def new_temporary_password() -> str:
    """About 92 bits of randomness, e.g. `Kq7m-R2vT-x9pW-c4Zh`."""
    characters = "".join(secrets.choice(_TEMP_CHARACTERS) for _ in range(16))
    return "-".join(characters[i : i + 4] for i in range(0, 16, 4))


def password_problem(password: str) -> str | None:
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters."
    if len(password) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters."
    if len(set(password)) < 6:
        return "Use a wider mix of characters."
    return None
