"""Prepares the database: restricted application login, permissions, then migrations.

Runs as the database owner in the one-off `migrate` container. Safe to run repeatedly.
"""

import logging
from pathlib import Path

from alembic.config import Config
from psycopg import sql
from sqlalchemy import Connection, create_engine, text

from alembic import command
from app.core.settings import MigrationSettings

log = logging.getLogger("app.migrate")
BACKEND_DIR = Path(__file__).resolve().parent.parent


def alembic_config(connection: Connection, app_user: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.attributes["connection"] = connection
    config.attributes["app_user"] = app_user
    return config


def prepare_app_login(connection: Connection, settings: MigrationSettings) -> None:
    """Create the restricted login used by the API and worker, or update its password."""
    user = settings.db_app_user
    exists = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :user"), {"user": user})
    role = sql.Identifier(user)
    owner = sql.Identifier(settings.db_owner_user)
    statements = [
        sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
            sql.SQL("ALTER" if exists else "CREATE"),
            role,
            sql.Literal(settings.db_app_password.get_secret_value()),
        ),
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role),
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
        ).format(owner, role),
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT USAGE, SELECT ON SEQUENCES TO {}"
        ).format(owner, role),
    ]
    with connection.connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def main(settings: MigrationSettings | None = None) -> None:
    settings = settings or MigrationSettings()
    engine = create_engine(settings.owner_database_url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            prepare_app_login(connection, settings)
            command.upgrade(alembic_config(connection, settings.db_app_user), "head")
    finally:
        engine.dispose()
    log.info("Database is up to date")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    main()
