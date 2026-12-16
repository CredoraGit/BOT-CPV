"""Settings read from environment variables (.env). Secrets are never written in code."""

from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class DatabaseSettings(BaseSettings):
    # Never show a rejected value in an error message: it could be a secret.
    model_config = SettingsConfigDict(hide_input_in_errors=True)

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


class Settings(DatabaseSettings):
    """Used by the API and the worker. Holds only the restricted database login."""

    # One or more keys separated by commas. The first encrypts; all of them can decrypt.
    encryption_keys: SecretStr
    fingerprint_key: SecretStr

    # Header holding the visitor's address. nginx sets X-Real-IP. Behind Cloudflare use
    # CF-Connecting-IP, but only when Cloudflare is the sole way to reach the server.
    client_ip_header: str = "X-Real-IP"

    @field_validator("encryption_keys")
    @classmethod
    def check_encryption_keys(cls, value: SecretStr) -> SecretStr:
        for key in split_keys(value):
            try:
                Fernet(key)
            except ValueError:
                raise ValueError("each key must be 32 random bytes in URL-safe base64") from None
        if not split_keys(value):
            raise ValueError("at least one key is required")
        return value

    @field_validator("fingerprint_key")
    @classmethod
    def check_fingerprint_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("must be at least 32 characters")
        return value


class MigrationSettings(DatabaseSettings):
    """Used only by the one-off migrate container, which may change the database structure."""

    db_owner_user: str = "cpv_owner"
    db_owner_password: SecretStr

    @property
    def owner_database_url(self) -> URL:
        return self.database_url.set(
            username=self.db_owner_user,
            password=self.db_owner_password.get_secret_value(),
        )


def split_keys(value: SecretStr) -> list[str]:
    return [key.strip() for key in value.get_secret_value().split(",") if key.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
