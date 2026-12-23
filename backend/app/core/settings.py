"""Settings read from environment variables (.env). Secrets are never written in code."""

import re
from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, ValidationInfo, field_validator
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

    # Servers the Email CPV API may be sent to, separated by commas.
    email_api_hosts: str = ""
    # Vendor keys used as {{secret:NAME}}, written as NAME=value;OTHER_NAME=value
    email_api_secrets: SecretStr = SecretStr("")
    email_api_timeout_seconds: float = Field(15, gt=0, le=60)

    # DNC check (Etisalat DNCR). Without id and secret, cases wait.
    dnc_token_url: str = ""
    dnc_check_url: str = ""
    dnc_client_id: str = ""
    dnc_client_secret: SecretStr = SecretStr("")
    dnc_timeout_seconds: float = Field(15, gt=0, le=30)
    # An answer for the same number may be used again for this long.
    dnc_fresh_minutes: int = Field(15, ge=1, le=60)

    # Mark on the dashboard. Display only.
    dnc_limit_percent: float = Field(5, gt=0, le=50)

    # Calling system. Without a key, cases wait and nobody is called.
    bot_api_url: str = ""
    bot_api_key: SecretStr = SecretStr("")
    bot_agency_name: str = ""
    bot_timeout_seconds: float = Field(15, gt=0, le=60)
    # Results are matched with calls of this many minutes. Without the assumption below, a call
    # without a result is a tech error after this time.
    bot_result_minutes: int = Field(60, ge=1, le=1440)
    # Phase 1 (plan, D32): no result after this time means nobody answered. 0 switches it off.
    bot_no_answer_minutes: int = Field(15, ge=0, le=60)
    # After this many calls in a row without a result, the results themselves are missing (A29).
    bot_no_answer_limit: int = Field(30, ge=1, le=1000)
    max_calls_per_process: int = Field(10, ge=1, le=1000)
    # How often one case can be corrected and called again.
    max_reinitiations: int = Field(3, ge=0, le=20)

    # Alerts to IT. Without a host, sender and recipient, alerts are only shown on screen.
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    # starttls (usually port 587), tls (usually port 465), or none (not in production)
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    # Separated by commas
    alert_recipients: str = ""

    @property
    def alert_addresses(self) -> list[str]:
        return _parts(self.alert_recipients, ",")

    @property
    def alerts_ready(self) -> bool:
        return bool(self.smtp_host and self.smtp_from and self.alert_addresses)

    @field_validator("smtp_security")
    @classmethod
    def check_smtp_security(cls, value: str, info: ValidationInfo) -> str:
        if value == "none" and info.data.get("environment") == "production":
            raise ValueError("must be starttls or tls")
        return value

    @field_validator("smtp_from", "alert_recipients")
    @classmethod
    def check_addresses(cls, value: str) -> str:
        for address in _parts(value, ","):
            if not re.fullmatch(r"[^@\s<>,]+@[^@\s<>,]+", address):
                raise ValueError("write plain email addresses, separated by commas")
        return value

    @property
    def dnc_ready(self) -> bool:
        secret = self.dnc_client_secret.get_secret_value()
        return all((self.dnc_token_url, self.dnc_check_url, self.dnc_client_id, secret))

    @property
    def bot_ready(self) -> bool:
        key = self.bot_api_key.get_secret_value()
        return all((self.bot_api_url, key, self.bot_agency_name))

    @field_validator("dnc_token_url", "dnc_check_url", "bot_api_url")
    @classmethod
    def check_url(cls, value: str, info: ValidationInfo) -> str:
        allowed = ("https://",) if info.data.get("environment") == "production" else ("http",)
        if value and not value.startswith(allowed):
            raise ValueError("must start with https://")
        return value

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

    @field_validator("email_api_secrets")
    @classmethod
    def check_email_api_secrets(cls, value: SecretStr) -> SecretStr:
        for part in _parts(value.get_secret_value(), ";"):
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*=[\x21-\x7e]+", part):
                raise ValueError("write NAME=value;OTHER_NAME=value, with names in capital letters")
        return value

    @property
    def approved_email_hosts(self) -> list[str]:
        hosts = _parts(self.email_api_hosts, ",")
        return [host.lower().rstrip("/").removesuffix(":443") for host in hosts]

    @property
    def vendor_secrets(self) -> dict[str, str]:
        parts = _parts(self.email_api_secrets.get_secret_value(), ";")
        return dict(part.split("=", 1) for part in parts)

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


def _parts(value: str, separator: str) -> list[str]:
    return [part.strip() for part in value.split(separator) if part.strip()]


def split_keys(value: SecretStr) -> list[str]:
    return _parts(value.get_secret_value(), ",")


@lru_cache
def get_settings() -> Settings:
    return Settings()
