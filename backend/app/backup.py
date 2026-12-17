"""Encrypted backups of the database. Runs in its own container.

docker compose exec backup python -m app.backup list
docker compose exec backup python -m app.backup now
docker compose exec backup python -m app.backup restore FILE

Every night at 02:00 (Dubai), after the old cases are deleted, a backup is made. It only counts
when it was restored into a temporary database and the data in it could be read.

A file can also be opened without this program, with standard tools and BACKUP_PASSPHRASE:
gpg --decrypt FILE | pg_restore --list
"""

import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path

from psycopg import sql
from pydantic import SecretStr, field_validator
from sqlalchemy import Connection, create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import migrate
from app.core import clock
from app.core.database import get_session_factory
from app.core.errors import Refused
from app.core.heartbeat import BACKUP, beat
from app.core.settings import MigrationSettings
from app.models import Case
from app.services.audit import SERVER_COMMAND, AuditAction, record
from app.workflow.recovery import stop_after_restore

log = logging.getLogger("app.backup")

START = time(2)
KEEP = timedelta(days=30)
# The database that a restore replaced is kept this long, in case the wrong file was chosen.
KEEP_REPLACED = timedelta(days=7)
TRY_AGAIN = timedelta(hours=1)
NAME = "cpv-%Y%m%d-%H%M%S.dump.gpg"
STAMP = "%Y%m%d%H%M%S"


class BackupFailed(Exception):
    pass


class BackupSettings(MigrationSettings):
    backup_passphrase: SecretStr
    backup_folder: Path = Path("/backups")

    @field_validator("backup_passphrase")
    @classmethod
    def check_passphrase(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32 or "\n" in value.get_secret_value():
            raise ValueError("must be at least 32 characters, on one line")
        return value


# --- Files -----------------------------------------------------------------------------------


def made_at(file: Path) -> datetime:
    """From the name, because copying a file can change its date."""
    return datetime.strptime(file.name, NAME).replace(tzinfo=clock.GST)


def files(settings: BackupSettings) -> list[Path]:
    """The newest first."""
    return sorted(settings.backup_folder.glob("cpv-*.dump.gpg"), reverse=True)


def is_due(settings: BackupSettings) -> bool:
    """Also when the server was off at 02:00, and when there is no backup yet."""
    now = clock.now().astimezone(clock.GST)
    slot = datetime.combine(now.date(), START, clock.GST)
    if slot > now:
        slot -= timedelta(days=1)
    newest = next(iter(files(settings)), None)
    return newest is None or made_at(newest) < slot


# --- Programs --------------------------------------------------------------------------------


def _pipe(settings: BackupSettings, first: Sequence, second: Sequence, output: Path | None = None):
    """Runs `first | second`. The commands that start with "gpg" get the passphrase."""
    environment = os.environ | {
        "PGHOST": settings.db_host,
        "PGPORT": str(settings.db_port),
        "PGUSER": settings.db_owner_user,
        "PGPASSWORD": settings.db_owner_password.get_secret_value(),
    }
    with tempfile.TemporaryDirectory() as home:

        def start(command: Sequence, **pipes) -> subprocess.Popen:
            if command[0] != "gpg":
                return subprocess.Popen(command, env=environment, **pipes)  # noqa: S603
            # Not as an argument, because other programs can see those.
            read, write = os.pipe()
            os.write(write, settings.backup_passphrase.get_secret_value().encode() + b"\n")
            os.close(write)
            options = ["--homedir", home, "--batch", "--quiet", "--pinentry-mode", "loopback"]
            options += ["--passphrase-fd", str(read)]
            try:
                command = ["gpg", *options, *command[1:]]
                return subprocess.Popen(command, pass_fds=(read,), **pipes)  # noqa: S603
            finally:
                os.close(read)

        # An error text of pg_restore can contain data, so it is not shown.
        quiet = {"stderr": subprocess.DEVNULL} if "pg_restore" in second else {}
        with open(output or os.devnull, "wb") as target:
            one = start(first, stdout=subprocess.PIPE)
            two = start(second, stdin=one.stdout, stdout=target, **quiet)
            # So that the first program stops when the second one does.
            one.stdout.close()
            codes = {second[0]: two.wait(), first[0]: one.wait()}
    failed = [f"{name} (code {code})" for name, code in codes.items() if code]
    if failed:
        raise BackupFailed(f"Failed: {', '.join(failed)}")


# --- Databases -------------------------------------------------------------------------------


@contextmanager
def _connect(settings: BackupSettings, database: str) -> Iterator[Connection]:
    """As the owner, outside a transaction: databases cannot be created inside one."""
    url = settings.owner_database_url.set(database=database)
    engine = create_engine(url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def _execute(connection: Connection, statement: str, *names: str) -> None:
    query = sql.SQL(statement).format(*map(sql.Identifier, names))
    with connection.connection.cursor() as cursor:
        cursor.execute(query)


def _drop(settings: BackupSettings, database: str) -> None:
    with _connect(settings, "postgres") as connection:
        _execute(connection, "DROP DATABASE IF EXISTS {} WITH (FORCE)", database)


def _restore_into(settings: BackupSettings, file: Path, database: str) -> None:
    _drop(settings, database)
    with _connect(settings, "postgres") as connection:
        _execute(connection, "CREATE DATABASE {} TEMPLATE template0", database)
    restore = ["pg_restore", "--exit-on-error", "--single-transaction", "--dbname", database]
    _pipe(settings, ["gpg", "--decrypt", str(file)], restore)


def _check_contents(connection: Connection) -> int:
    """Reads the newest case, which also proves that ENCRYPTION_KEYS fit. Returns their number."""
    with Session(connection) as db:
        db.scalar(select(Case.field_values).order_by(Case.id.desc()).limit(1))
    # Without this row the program does not know the structure of the database.
    if not connection.scalar(text("SELECT version_num FROM alembic_version")):
        raise BackupFailed("The backup has no database version")
    return connection.scalar(text("SELECT count(*) FROM cases"))


# --- Making a backup -------------------------------------------------------------------------


def create(settings: BackupSettings) -> Path:
    folder = settings.backup_folder
    folder.mkdir(parents=True, exist_ok=True)
    now = clock.now().astimezone(clock.GST)
    unfinished = folder / "unfinished.tmp"
    test_database = f"{settings.db_name}_backup_test"
    encrypt = ["gpg", "--symmetric", "--cipher-algo", "AES256", "--compress-algo", "none"]
    encrypt += ["--yes", "--output", "-"]
    try:
        _pipe(settings, ["pg_dump", "-Fc", settings.db_name], encrypt, unfinished)
        _restore_into(settings, unfinished, test_database)
        with _connect(settings, test_database) as connection:
            cases = _check_contents(connection)
        file = unfinished.rename(folder / now.strftime(NAME))
    finally:
        unfinished.unlink(missing_ok=True)
        _drop(settings, test_database)
    with get_session_factory().begin() as db:
        beat(db, BACKUP)
    log.info("Backup %s made and tested: %s cases, %s KB", file.name, cases, _kilobytes(file))
    _clean_up(settings, now)
    return file


def _clean_up(settings: BackupSettings, now: datetime) -> None:
    """Only after a new backup, so the last one is never deleted."""
    for file in files(settings):
        if made_at(file) < now - KEEP:
            file.unlink()
            log.info("Backup %s deleted: older than %s days", file.name, KEEP.days)
    prefix = _replaced(settings, "")
    with _connect(settings, "postgres") as connection:
        names = connection.scalars(
            text("SELECT datname FROM pg_database WHERE starts_with(datname, :prefix)"),
            {"prefix": prefix},
        ).all()
    for name in names:
        stamp = datetime.strptime(name.removeprefix(prefix), STAMP).replace(tzinfo=clock.GST)
        if stamp < now - KEEP_REPLACED:
            _drop(settings, name)


def _replaced(settings: BackupSettings, stamp: str) -> str:
    return f"{settings.db_name}_before_restore_{stamp}"


def _kilobytes(file: Path) -> int:
    return file.stat().st_size // 1024


# --- Restoring -------------------------------------------------------------------------------


def restore(settings: BackupSettings, name: str) -> int:
    """Puts the backup in the place of the database. Returns how many cases were stopped."""
    file = settings.backup_folder / Path(name).name
    if not file.is_file():
        raise Refused(f"There is no backup with this name in {settings.backup_folder}.")
    if _in_use(settings):
        raise Refused("The platform is still running. Run first: docker compose stop api worker")
    new = f"{settings.db_name}_restoring"
    try:
        _restore_into(settings, file, new)
        # The backup may be older than the program.
        migrate.main(settings.model_copy(update={"db_name": new}))
        with _connect(settings, new) as connection:
            _check_contents(connection)
        stopped = _prepare(settings, new, file)
        with _connect(settings, new) as connection:
            # Otherwise the database is slow at first, because it does not know its own contents.
            connection.execute(text("ANALYZE"))
        replaced = _replaced(settings, clock.now().astimezone(clock.GST).strftime(STAMP))
        with _connect(settings, "postgres") as connection:
            try:
                _execute(connection, "ALTER DATABASE {} RENAME TO {}", settings.db_name, replaced)
            except DBAPIError:
                raise Refused("The database is in use. Stop the platform and try again.") from None
            _execute(connection, "ALTER DATABASE {} RENAME TO {}", new, settings.db_name)
    finally:
        _drop(settings, new)
    return stopped


def _in_use(settings: BackupSettings) -> bool:
    with _connect(settings, "postgres") as connection:
        # Not the database's own clean-up, which also runs while the platform is stopped.
        query = text(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = :name AND backend_type = 'client backend'"
        )
        return connection.scalar(query, {"name": settings.db_name}) > 0


def _prepare(settings: BackupSettings, database: str, file: Path) -> int:
    engine = create_engine(settings.owner_database_url.set(database=database), hide_parameters=True)
    try:
        with Session(engine) as db:
            stopped = stop_after_restore(db, SERVER_COMMAND)
            record(
                db,
                SERVER_COMMAND,
                AuditAction.BACKUP_RESTORED,
                entity_type="backup",
                entity_id=file.name,
                details={"row_count": stopped},
            )
            beat(db, BACKUP)
            db.commit()
            return stopped
    finally:
        engine.dispose()


# --- Commands --------------------------------------------------------------------------------


def run(settings: BackupSettings, stop: threading.Event, interval: float = 60) -> None:
    log.info("Backups are made every night at %s (Dubai)", START.strftime("%H:%M"))
    not_before = clock.now()
    while not stop.is_set():
        try:
            if clock.now() >= not_before and is_due(settings):
                create(settings)
        except Exception as error:
            not_before = clock.now() + TRY_AGAIN
            # Only our own texts, because others can contain data.
            detail = str(error) if isinstance(error, BackupFailed) else type(error).__name__
            log.error("No backup was made. %s. Trying again in an hour.", detail)
        stop.wait(interval)


def show(settings: BackupSettings) -> None:
    found = files(settings)
    for file in found:
        print(f"{file.name}  {made_at(file):%d %b %Y %H:%M}  {_kilobytes(file):,} KB")
    if not found:
        print("No backups yet.")


def restore_command(settings: BackupSettings, name: str) -> None:
    print(f"This replaces the whole database with {name}.")
    print("Everything that happened after this backup is lost.")
    if input("Type RESTORE to continue: ").strip() != "RESTORE":
        raise Refused("Nothing was changed.")
    stopped = restore(settings, name)
    print("\nRestored. Start the platform again with: docker compose up -d")
    print(f"Open cases that were stopped, so nobody is called twice: {stopped}")
    print("An Admin lets them continue on the Tech errors page.")
    print(f"The old database is kept for {KEEP_REPLACED.days} days.")


def main(arguments: list[str]) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # Files are only readable for the owner.
    os.umask(0o077)
    settings = BackupSettings()
    try:
        match arguments:
            case []:
                stop = threading.Event()
                for sig in (signal.SIGTERM, signal.SIGINT):
                    signal.signal(sig, lambda *_: stop.set())
                run(settings, stop)
            case ["now"]:
                create(settings)
            case ["list"]:
                show(settings)
            case ["restore", name]:
                restore_command(settings, name)
            case _:
                print(__doc__)
                return 2
    except (Refused, BackupFailed) as error:
        print(f"Not done: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
