"""Encryption of customer data and secrets, and fingerprints for searching encrypted values."""

import hashlib
import hmac
import json
import unicodedata
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.core.settings import get_settings, split_keys


class DecryptionError(Exception):
    """The value was changed, or was encrypted with a key that is no longer in .env."""


@lru_cache
def _cipher() -> MultiFernet:
    return MultiFernet([Fernet(key) for key in split_keys(get_settings().encryption_keys)])


def encrypt(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _cipher().decrypt(token.encode()).decode()
    except InvalidToken:
        raise DecryptionError("A stored value could not be decrypted") from None


def reencrypt(token: str) -> str:
    """Encrypt an existing value again with the newest key."""
    try:
        return _cipher().rotate(token.encode()).decode()
    except InvalidToken:
        raise DecryptionError("A stored value could not be decrypted") from None


def fingerprint(purpose: str, value: str) -> str:
    """Same value, same fingerprint: lets us find an encrypted value without decrypting.

    The result cannot be turned back into the value without FINGERPRINT_KEY. Capital letters
    and extra spaces are ignored. `purpose` (e.g. "mobile") keeps different fields apart.
    """
    normalised = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    key = get_settings().fingerprint_key.get_secret_value().encode()
    return hmac.new(key, f"{purpose}\0{normalised}".encode(), hashlib.sha256).hexdigest()


class EncryptedText(TypeDecorator[str]):
    """Database column that is encrypted when saved and decrypted when read."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        return None if value is None else encrypt(value)

    def process_result_value(self, value: str | None, dialect) -> str | None:
        return None if value is None else decrypt(value)


class EncryptedJson(EncryptedText):
    """The same for a dictionary."""

    cache_ok = True

    def process_bind_param(self, value: dict | None, dialect) -> str | None:
        return super().process_bind_param(None if value is None else json.dumps(value), dialect)

    def process_result_value(self, value: str | None, dialect) -> dict | None:
        text = super().process_result_value(value, dialect)
        return None if text is None else json.loads(text)
