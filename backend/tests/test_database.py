import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from alembic import command
from app import migrate
from app.core.settings import MigrationSettings


def test_migrations_can_run_again():
    migrate.main()


def test_migrations_match_the_models():
    settings = MigrationSettings()
    engine = create_engine(settings.owner_database_url)
    with engine.begin() as connection:
        command.check(migrate.alembic_config(connection, settings.db_app_user))


@pytest.mark.parametrize(
    "statement", ["CREATE TABLE not_allowed (id int)", "DROP TABLE service_heartbeats"]
)
def test_application_login_cannot_change_the_structure(db, statement):
    with pytest.raises(ProgrammingError):
        db.execute(text(statement))


def test_application_login_is_not_a_superuser(db):
    assert db.scalar(text("SELECT current_setting('is_superuser')")) == "off"


def test_times_are_utc(db):
    assert db.scalar(text("SHOW timezone")) == "UTC"


def test_passwords_are_not_shown_when_settings_are_printed():
    settings = MigrationSettings()
    for secret in (settings.db_app_password, settings.db_owner_password):
        assert secret.get_secret_value() not in repr(settings)
