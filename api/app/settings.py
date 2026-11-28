"""Settings, read from the environment and the repository's `.env`.

Every value has a default that works against `docker compose` on the local 803x ports, so a
fresh checkout runs with no `.env` at all. Production refuses to start on the development
defaults (see `production_errors`).
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

DEV_SECRET_KEY = "dev-only-secret-key-do-not-use-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["local", "test", "production"] = "local"

    database_url: str = "postgresql+asyncpg://parley:parley@localhost:8032/parley"
    test_database_url: str = "postgresql+asyncpg://parley:parley@localhost:8032/parley_test"

    # Signs session cookies and seals provider keys and OAuth tokens at rest.
    secret_key: str = DEV_SECRET_KEY

    @field_validator("secret_key")
    @classmethod
    def _blank_secret_is_unset(cls, value: str) -> str:
        # A `SECRET_KEY=` line copied from .env.example means "not set", not an empty key.
        # Production still refuses the development key (see production_errors).
        return value or DEV_SECRET_KEY

    app_url: str = "http://localhost:8030"
    api_url: str = "http://localhost:8031"

    # A local folder in development (relative to api/), an s3:// bucket URL in production.
    storage_url: str = ".storage"

    anthropic_api_key: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    findymail_api_key: str = ""
    millionverifier_api_key: str = ""

    # Account mail goes through Resend when a key is set, otherwise over SMTP to Mailpit.
    resend_api_key: str = ""
    smtp_host: str = "localhost"
    smtp_port: int = 8035
    mail_from: str = "Parley <hello@parley.local>"

    # Account links and sessions.
    verify_ttl_minutes: int = 60 * 48
    reset_ttl_minutes: int = 60
    session_ttl_days: int = 14

    # Per-IP and per-address throttles on the anonymous auth routes (app.throttle). Tests that
    # aren't about throttling switch them off.
    auth_throttles: bool = True

    @property
    def cookie_secure(self) -> bool:
        """Send the session cookie over HTTPS only, whenever the web app is served over HTTPS."""
        return self.app_url.startswith("https://")

    def production_errors(self) -> list[str]:
        """Reasons this configuration is unsafe to serve in production; empty when it's fine."""
        if self.environment != "production":
            return []
        errors: list[str] = []
        if self.secret_key == DEV_SECRET_KEY or len(self.secret_key) < 32:
            errors.append("SECRET_KEY must be set to a random value of at least 32 characters")
        if not self.app_url.startswith("https://"):
            errors.append("APP_URL must use https")
        if not self.api_url.startswith("https://"):
            errors.append("API_URL must use https")
        return errors


@lru_cache
def get_settings() -> Settings:
    return Settings()
