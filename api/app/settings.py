"""Settings, read from the environment and the repository's `.env`.

Every value has a default that works against `docker compose` on the local 803x ports, so a
fresh checkout runs with no `.env` at all. Production refuses to start on the development
defaults (see `production_errors`).
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

DEV_SECRET_KEY = "dev-only-secret-key-do-not-use-in-production"

NEON_DEV_AUTH_URL = (
    "https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # `ENVIRONMENT`, or `ENV` as the plan writes it.
    environment: Literal["local", "test", "production"] = Field(
        "local", validation_alias=AliasChoices("environment", "env")
    )

    database_url: str = "postgresql+asyncpg://parley:parley@localhost:8032/parley"
    test_database_url: str = "postgresql+asyncpg://parley:parley@localhost:8032/parley_test"

    # Seals provider keys and OAuth tokens at rest, signs unsubscribe links, and derives the
    # development issuer's signing key.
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

    # Neon Auth (plan section 13, M1a). The API verifies the bearer JWTs it issues against
    # `{neon_auth_url}/.well-known/jwks.json`. A public URL, not a secret; the default is the
    # `dev` branch of the `parley` Neon project, and production points at `main`.
    neon_auth_url: str = NEON_DEV_AUTH_URL

    # Trust JWTs signed by a local Ed25519 key as well, and serve `/api/dev/*` to mint them. For
    # backend tests, Playwright and local demos only; production refuses to start with it on.
    auth_dev_issuer: bool = False

    # `fake` swaps the Claude Messages API for the scripted FakeLLM, and `fake_providers` swaps
    # Gmail, People Data Labs, Apollo, Findymail and MillionVerifier for in-process fakes. The
    # end-to-end stack (`make e2e`) runs with both; production refuses either.
    llm: Literal["anthropic", "fake"] = "anthropic"
    fake_providers: bool = False

    # The model behind every role (plan section 7.2).
    anthropic_model: str = "claude-opus-5-5"
    # Tokens one search (or a recruiter's Today conversation) may spend on agent runs per day,
    # in the recruiter's time zone. Past it, agent work pauses until tomorrow and a notice
    # says so (plan section 7.1).
    search_daily_tokens: int = Field(2_000_000, ge=1)

    # How often the worker looks for due work. `make e2e` shortens it so specs don't wait.
    worker_tick_seconds: float = Field(5.0, gt=0, le=300)
    # How long a send waits before trying Gmail again after a failure worth retrying (rate
    # limit, Google down). `make e2e` shortens it so a spec sees the retries run out.
    send_retry_seconds: float = Field(300.0, gt=0, le=3600)
    # How often the mail job reads each connected Gmail for replies and bounces (plan section
    # 8: every two minutes). `make e2e` shortens it so a spec sees a reply arrive quickly.
    mail_poll_seconds: float = Field(120.0, gt=0, le=3600)

    # Logs (app.observability): one JSON object per line with `json`, plain text with `text`.
    # Unset means JSON in production and text elsewhere.
    log_format: Literal["text", "json"] | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "debug", "info", "warning", "error"] = (
        "INFO"
    )
    # Error reporting: with a DSN, errors and uncaught exceptions go to Sentry. Empty sends
    # nothing anywhere; errors are still in the logs.
    sentry_dsn: str = ""
    # The deployed commit, for the error reports. Render sets RENDER_GIT_COMMIT.
    release: str = Field("", validation_alias=AliasChoices("release", "render_git_commit"))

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
        if not self.neon_auth_url.startswith("https://"):
            errors.append("NEON_AUTH_URL must use https")
        if self.neon_auth_url.rstrip("/") == NEON_DEV_AUTH_URL:
            errors.append(
                "NEON_AUTH_URL must point at the main branch's auth: the dev branch would let "
                "anyone who signed up there sign in to production"
            )
        if self.auth_dev_issuer:
            errors.append("AUTH_DEV_ISSUER must be off: it lets anyone mint a sign-in token")
        if self.llm != "anthropic":
            errors.append("LLM must be anthropic, not the scripted fake")
        if self.fake_providers:
            errors.append("FAKE_PROVIDERS must be off")
        if not self.millionverifier_api_key:
            errors.append(
                "MILLIONVERIFIER_API_KEY must be set: every email is verified before it's sent"
            )
        if not (self.google_client_id and self.google_client_secret):
            errors.append(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set: approved email is sent "
                "from the recruiter's Gmail"
            )
        return errors

    def production_warnings(self) -> list[str]:
        """Settings production can run without, at a cost worth knowing about at startup."""
        if self.environment != "production":
            return []
        warnings: list[str] = []
        if not self.sentry_dsn:
            warnings.append(
                "SENTRY_DSN isn't set: errors are written to the logs but nobody is alerted"
            )
        if not self.findymail_api_key:
            warnings.append(
                "FINDYMAIL_API_KEY isn't set: Parley can't find work emails, so the Writer "
                "writes on LinkedIn when a candidate has no address"
            )
        return warnings

    def refuse_unsafe(self, process: str) -> None:
        """Raise when this configuration is unsafe for production; log the warnings."""
        problems = self.production_errors()
        if problems:
            listed = "\n  - ".join(problems)
            raise RuntimeError(
                f"Parley's {process} can't start in production with these settings:\n  - {listed}"
            )
        for warning in self.production_warnings():
            logging.getLogger("parley.settings").warning(warning)


@lru_cache
def get_settings() -> Settings:
    return Settings()
