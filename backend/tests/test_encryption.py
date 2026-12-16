import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError
from sqlalchemy import Column, Integer, MetaData, Table, insert, select, text

from app.core import encryption
from app.core.encryption import DecryptionError, EncryptedText, decrypt, encrypt, fingerprint
from app.core.settings import Settings, get_settings


@pytest.fixture
def use_keys(monkeypatch):
    def use(*keys):
        changed = get_settings().model_copy(update={"encryption_keys": SecretStr(",".join(keys))})
        monkeypatch.setattr(encryption, "get_settings", lambda: changed)
        encryption._cipher.cache_clear()

    yield use
    encryption._cipher.cache_clear()


@pytest.mark.parametrize("value", ["+971501234821", "", "مرحبا، أحمد"])
def test_round_trip(value):
    token = encrypt(value)
    assert decrypt(token) == value
    assert not value or value not in token


def test_same_value_is_stored_differently_each_time():
    assert encrypt("same") != encrypt("same")


def test_changed_value_is_refused():
    token = encrypt("+971501234821")
    middle = len(token) // 2
    changed = token[:middle] + ("A" if token[middle] != "A" else "B") + token[middle + 1 :]
    with pytest.raises(DecryptionError):
        decrypt(changed)


def test_keys_can_be_replaced_without_losing_data(use_keys):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    use_keys(old)
    token = encrypt("keep me")
    use_keys(new, old)
    assert decrypt(token) == "keep me"
    moved = encryption.reencrypt(token)
    use_keys(new)
    assert decrypt(moved) == "keep me"
    with pytest.raises(DecryptionError):
        decrypt(token)


def test_fingerprint_finds_the_same_value_only():
    assert fingerprint("name", "Omar  Hassan ") == fingerprint("name", "omar hassan")
    assert fingerprint("name", "Omar Hassan") != fingerprint("name", "Omar Hasan")
    assert fingerprint("mobile", "123") != fingerprint("reference", "123")


def test_column_is_encrypted_in_the_database(db):
    table = Table(
        "encryption_test",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("secret", EncryptedText),
        prefixes=["TEMPORARY"],
    )
    table.create(db.connection())
    db.execute(
        insert(table), [{"id": 1, "secret": "784-1990-1234567-1"}, {"id": 2, "secret": None}]
    )
    raw = db.scalar(text("SELECT secret FROM encryption_test WHERE id = 1"))
    assert "1234567" not in raw
    saved = list(db.scalars(select(table.c.secret).order_by(table.c.id)))
    assert saved == ["784-1990-1234567-1", None]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ENCRYPTION_KEYS", "my-bad-key"),
        ("ENCRYPTION_KEYS", " , "),
        ("FINGERPRINT_KEY", "too-short"),
    ],
)
def test_bad_keys_stop_the_start_without_being_shown(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as error:
        Settings()
    assert value not in str(error.value)
