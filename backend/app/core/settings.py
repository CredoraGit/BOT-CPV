"""Settings read from environment variables (.env). Secrets are never written in code."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings
from sqlalchemy import URL


class Settings(BaseSettings):
    """Used by the API and the worker. Holds only the restricted database login."""

    environment: str = "production"
    db_host: str = "postgres"
    db_port: int = 5432
    db_name: str = "cpv"
    db_app_user: str = "cpv_app"
    db_app_password: SecretStr

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.db_app_user,
            password=self.db_app_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


class MigrationSettings(Settings):
    """Used only by the one-off migrate container, which may change the database structure."""

    db_owner_user: str = "cpv_owner"
    db_owner_password: SecretStr

    @property
    def owner_database_url(self) -> URL:
        return self.database_url.set(
            username=self.db_owner_user,
            password=self.db_owner_password.get_secret_value(),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
