"""A backup is encrypted, tested, and brings everything back (build step 14)."""

import subprocess
import threading
from datetime import datetime, timedelta

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app import backup
from app.backup import BackupFailed, BackupSettings
from app.core import clock
from app.core.database import get_engine
from app.core.errors import Refused
from app.core.heartbeat import BACKUP, is_alive
from app.models import AuditEntry, BotCallAttempt, Role
from app.workflow import recovery
from tests.helpers import add_user
from tests.test_dashboard import put
from tests.test_results import NO_ANSWER, VERIFIED, called
from tests.test_results import vendor as vendor  # noqa: PLC0414
from tests.test_retention import rows
from tests.world import log_of


@pytest.fixture
def settings(tmp_path, db):
    settings = BackupSettings(backup_folder=tmp_path)
    yield settings
    for name in databases(settings):
        if "_before_restore_" in name:
            backup._drop(settings, name)


def databases(settings):
    with backup._connect(settings, "postgres") as connection:
        return set(connection.scalars(text("SELECT datname FROM pg_database")))


def restore(settings, db, file):
    """The program is stopped first."""
    db.close()
    get_engine().dispose()
    return backup.restore(settings, file.name)


def test_backup_is_encrypted_tested_and_announced(world, vendor, settings, db):
    add_user(db, "qa@example.com", Role.USER)
    vendor(called(world), **VERIFIED, transcript="Bot: Hello")
    before = databases(settings)
    file = backup.create(settings)
    assert backup.files(settings) == [file]
    assert file.name == f"cpv-{clock.now().astimezone(clock.GST):%Y%m%d}" + file.name[12:]
    content = file.read_bytes()
    for readable in (b"PGDMP", b"qa@example.com", b"ENBD", b"CREATE TABLE"):
        assert readable not in content
    assert is_alive(db, BACKUP)
    # Nothing else is left behind.
    assert databases(settings) == before
    assert list(settings.backup_folder.iterdir()) == [file]


def test_it_can_be_opened_with_standard_tools(world, settings, tmp_path):
    """As described in the README, in case this program is no longer available."""
    file = backup.create(settings)
    secret = tmp_path / "secret"
    secret.write_text(settings.backup_passphrase.get_secret_value())
    command = (
        f"gpg --batch --homedir {tmp_path} --pinentry-mode loopback --passphrase-file {secret} "
        f"--decrypt {file} | pg_restore --list"
    )
    listed = subprocess.run(  # noqa: S603
        ["/bin/sh", "-c", command], capture_output=True, text=True, check=True
    )
    assert "TABLE DATA public cases" in listed.stdout


def test_restore_brings_everything_back(world, vendor, settings, db):
    case_id = called(world)
    vendor(case_id, **VERIFIED, transcript="Bot: Hello")
    values, events = world.case(case_id).field_values, len(world.case(case_id).events)
    db.commit()
    saved = rows(db)
    file = backup.create(settings)

    # Later everything goes wrong.
    world.add("11")
    db.execute(text("DELETE FROM cases WHERE id = :id"), {"id": case_id})
    db.commit()
    assert restore(settings, db, file) == 0

    back = rows(db)
    # The restore itself is written to the audit log, and the backup was noted.
    assert back.pop("audit_log") == saved.pop("audit_log") + 1
    assert back.pop("service_heartbeats") == saved.pop("service_heartbeats") + 1
    assert back == saved
    assert world.case(case_id).field_values == values
    assert len(world.case(case_id).events) == events
    entry = db.scalars(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).one()
    assert (entry.action, entry.entity_id) == ("BACKUP_RESTORED", file.name)
    # The rights of the program are the same: it works, but cannot change the audit log.
    assert world.add("12") > case_id
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM audit_log"))
    db.rollback()
    with backup._connect(settings, settings.db_name) as owner, pytest.raises(DBAPIError):
        owner.execute(text("DELETE FROM audit_log"))
    # The replaced database is kept for a week.
    [old] = [name for name in databases(settings) if "_before_restore_" in name]
    world.clock.move(days=6)
    backup._clean_up(settings, clock.now())
    assert old in databases(settings)
    world.clock.move(days=2)
    backup._clean_up(settings, clock.now())
    assert old not in databases(settings)


def test_nobody_is_contacted_by_itself_after_a_restore(world, vendor, settings, db):
    """These cases may have moved on after the backup was made."""
    cases = {"calling": called(world, "11"), "retry": called(world, "12")}
    vendor(cases["retry"], **NO_ANSWER)
    cases["queued"] = put(world, "BOT_CALL_QUEUED")
    cases["email"] = put(world, "EMAIL_CPV_QUEUED")
    cases["new"] = world.add("13")
    cases["done"] = put(world, "CPV_SUCCESS")
    file = backup.create(settings)
    assert restore(settings, db, file) == 5
    calls = len(log_of("bot_call"))
    world.clock.move(days=1)
    world.work()
    assert len(log_of("bot_call")) == calls
    assert {name: world.status(case_id) for name, case_id in cases.items()} == {
        "calling": ("TECH_ERROR", "BOT_NO_RESULT"),
        "retry": ("TECH_ERROR", "BOT_RESTORED"),
        "queued": ("TECH_ERROR", "BOT_RESTORED"),
        "email": ("TECH_ERROR", "EMAIL_RESTORED"),
        "new": ("TECH_ERROR", "DNC_RESTORED"),
        "done": ("CPV_SUCCESS", None),
    }
    assert "WAITING" not in db.scalars(select(BotCallAttempt.state)).all()
    # An Admin lets them continue, and is told that customers may have been contacted.
    assert all(group.count == group.maybe_contacted for group in recovery.groups(db))
    admin = add_user(db, "admin@example.com", Role.ADMIN)
    for name in ("new", "retry"):
        recovery.restart_case(db, admin, cases[name], None)
    world.work()
    assert world.status(cases["new"])[0] == "BOT_CALL_IN_PROGRESS"
    assert world.status(cases["retry"])[0] == "BOT_CALL_IN_PROGRESS"


def test_restore_refuses_while_the_platform_runs(world, settings, db):
    file = backup.create(settings)
    db.execute(select(1))
    with pytest.raises(Refused, match="stop api worker"):
        backup.restore(settings, file.name)
    with pytest.raises(Refused, match="no backup with this name"):
        backup.restore(settings, "../../etc/passwd")


@pytest.mark.parametrize("problem", ["passphrase", "damaged", "cut"])
def test_an_unusable_file_changes_nothing(world, settings, db, problem):
    case_id = world.add()
    file = backup.create(settings)
    content = file.read_bytes()
    if problem == "passphrase":
        settings = settings.model_copy(update={"backup_passphrase": SecretStr("wrong" * 10)})
    elif problem == "damaged":
        middle = len(content) // 2
        file.write_bytes(content[:middle] + bytes([content[middle] ^ 1]) + content[middle + 1 :])
    else:
        file.write_bytes(content[: len(content) // 2])
    before = databases(settings)
    with pytest.raises(BackupFailed):
        restore(settings, db, file)
    assert databases(settings) == before
    assert world.case(case_id) is not None


def test_a_backup_that_cannot_be_restored_does_not_count(world, settings, db, monkeypatch):
    def fail(_):
        raise BackupFailed("test")

    monkeypatch.setattr(backup, "_check_contents", fail)
    with pytest.raises(BackupFailed):
        backup.create(settings)
    assert list(settings.backup_folder.iterdir()) == []
    assert not is_alive(db, BACKUP)


def test_every_night_and_kept_for_30_days(world, settings, monkeypatch):
    def made(days, hour):
        day = datetime(2030, 1, 2, hour, 5, tzinfo=clock.GST) - timedelta(days=days)
        (settings.backup_folder / day.strftime(backup.NAME)).touch()

    # It is 12:00 on 2 January.
    assert backup.is_due(settings)
    made(1, 2)
    assert backup.is_due(settings)
    made(0, 2)
    assert not backup.is_due(settings)
    # 01:59 and 02:01 in the next night.
    world.clock.move(hours=13, minutes=59)
    assert not backup.is_due(settings)
    world.clock.move(minutes=2)
    assert backup.is_due(settings)

    made(28, 3)
    made(29, 1)
    file = backup.create(settings)
    days = [backup.made_at(file).day for file in backup.files(settings)]
    assert (len(backup.files(settings)), days) == (4, [3, 2, 1, 5])
    assert backup.files(settings)[0] == file


def test_a_failed_backup_is_tried_again_later(settings, monkeypatch, caplog, moving_clock):
    stop, tries = threading.Event(), []

    def fail(_):
        tries.append(1)
        if len(tries) == 1:
            threading.Timer(0.1, lambda: moving_clock.move(hours=2)).start()
        else:
            stop.set()
        raise ValueError("customer data")

    monkeypatch.setattr(backup, "create", fail)
    backup.run(settings, stop, 0.01)
    assert len(tries) == 2
    assert "customer data" not in caplog.text


def test_settings_and_commands(monkeypatch, tmp_path, capsys, db):
    with pytest.raises(ValidationError) as error:
        BackupSettings(backup_passphrase="short-one")  # noqa: S106
    assert "short-one" not in str(error.value)
    monkeypatch.setenv("BACKUP_FOLDER", str(tmp_path))
    assert backup.main(["list"]) == 0
    assert backup.main(["now"]) == 0
    assert backup.main(["nonsense"]) == 2
    [file] = tmp_path.iterdir()
    assert file.stat().st_mode & 0o077 == 0
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert backup.main(["restore", file.name]) == 1
    assert "Nothing was changed" in capsys.readouterr().out
