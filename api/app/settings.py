"""Settings, read from the environment and the repository's `.env`.

Every value has a default that works against `docker compose` on the local 803x ports, so a
fresh checkout runs with no `.env` at all. Production refuses to start on the development
defaults (see `production_errors`).
"""

import logging
import ssl
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]

DEV_SECRET_KEY = "dev-only-secret-key-do-not-use-in-production"

ANTHROPIC_MODEL = "claude-opus-5-5"
# The fastest Flash model that passed `make smoke-llm` (tool turn, scoring, classification).
GEMINI_MODEL = "gemini-3.5-flash-lite"

LLMProvider = Literal["anthropic", "gemini", "fake"]
FakeProvider = Literal["gmail", "pdl", "findymail", "millionverifier", "stripe"]
FAKE_PROVIDERS: tuple[FakeProvider, ...] = (
    "gmail",
    "pdl",
    "findymail",
    "millionverifier",
    "stripe",
)
LLMRole = Literal["chat", "source", "write", "calls"]
LLM_ROLES: tuple[LLMRole, ...] = ("chat", "source", "write", "calls")

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")

NEON_DEV_AUTH_URL = (
    "https://ep-lingering-pine-bewzbzg8.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth"
)


# The query parameters asyncpg takes in a URL: SQLAlchemy passes each one to `asyncpg.connect`
# as a keyword, and `prepared_statement_cache_size` to its own adapter.
ASYNCPG_QUERY = frozenset(
    {
        "ssl",
        "direct_tls",
        "timeout",
        "command_timeout",
        "statement_cache_size",
        "max_cached_statement_lifetime",
        "max_cacheable_statement_size",
        "passfile",
        "service",
        "servicefile",
        "target_session_attrs",
        "krbsrvname",
        "gsslib",
        "prepared_statement_cache_size",
    }
)


def asyncpg_url(value: str) -> str:
    """A Postgres URL in the form the async engine takes. Neon's console and `neon
    connection-string` give `postgresql://...?sslmode=require&channel_binding=require`: the
    scheme picks psycopg, which isn't installed, and asyncpg refuses both options. So the scheme
    becomes `postgresql+asyncpg`, `sslmode` becomes asyncpg's `ssl` with the same value, and
    `channel_binding`, which asyncpg has no option for, is dropped, as is `sslrootcert=system`
    (`engine_options` checks a verifying mode against the system's certificates). Any other
    libpq option asyncpg doesn't take (`application_name`, `options`, a certificate file) is
    refused by name, since asyncpg would fail on it at the first connection."""
    if not value:
        return value
    url = make_url(value)
    if url.drivername not in ("postgres", "postgresql", "postgresql+asyncpg"):
        return value
    query = {
        k: v
        for k, v in url.query.items()
        if k not in ("sslmode", "channel_binding") and (k, v) != ("sslrootcert", "system")
    }
    refused = sorted(k for k in query if k not in ASYNCPG_QUERY)
    if refused:
        raise ValueError(
            f"The database URL has {', '.join(refused)}, which asyncpg doesn't take. Remove "
            "them from the URL; sslmode and channel_binding can stay."
        )
    mode = url.query.get("sslmode")
    if mode is not None and "ssl" not in query:
        query["ssl"] = mode if isinstance(mode, str) else mode[-1]
    return url.set(drivername="postgresql+asyncpg", query=query).render_as_string(
        hide_password=False
    )


VERIFYING_SSL = ("verify-ca", "verify-full")


def engine_options(url: str) -> dict[str, Any]:
    """The `url` and `connect_args` to build an async engine from. For `ssl=verify-ca` or
    `verify-full`, asyncpg on its own looks for `PGSSLROOTCERT` or `~/.postgresql/root.crt` and
    fails the first connection when neither exists, as in the API's image. So those modes are
    taken out of the URL and passed as an SSL context built from the system's certificates,
    which checks the hostname for `verify-full` and only the chain for `verify-ca`. Any other
    URL is passed through unchanged."""
    if not url:
        return {"url": url, "connect_args": {}}
    parsed = make_url(url)
    mode = parsed.query.get("ssl")
    if mode not in VERIFYING_SSL:
        return {"url": url, "connect_args": {}}
    context = ssl.create_default_context()
    context.check_hostname = mode == "verify-full"
    return {
        "url": parsed.difference_update_query(["ssl"]).render_as_string(hide_password=False),
        "connect_args": {"ssl": context},
    }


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

    @field_validator("database_url", "test_database_url", "neon_auth_database_url")
    @classmethod
    def _asyncpg(cls, value: str) -> str:
        return asyncpg_url(value)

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

    # Uploaded files: a local folder in development (relative to api/), or `r2://{bucket}` for
    # Cloudflare R2 in production, reached through its S3-compatible endpoint.
    storage_url: str = ".storage"
    r2_endpoint: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""

    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    findymail_api_key: str = ""
    # People Data Labs, the people search every recruiter's searches run on
    # (`.docs/integrations.md` section 3). Unset, sourcing only scores imported people.
    pdl_api_key: str = ""
    millionverifier_api_key: str = ""

    # Stripe billing (`.docs/billing.md`): a restricted key (`rk_...`), the webhook endpoint's
    # signing secret, and the ids of the plan's monthly and annual prices. With FAKE_PROVIDERS
    # faking `stripe` none is needed; production refuses to start without them.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_monthly: str = ""
    stripe_price_annual: str = ""

    # Neon Auth (`.docs/auth.md`). The API verifies the JWTs Neon issues for a session
    # cookie against `{neon_auth_url}/.well-known/jwks.json`. A public URL, not a secret; the
    # default is the `dev` branch of the `parley` Neon project, and production points at `main`.
    neon_auth_url: str = NEON_DEV_AUTH_URL
    # The database of the branch NEON_AUTH_URL belongs to, where Neon keeps its `neon_auth`
    # tables (`app.identity.neon_auth_engine`). Empty means DATABASE_URL, which is right in
    # production. Locally DATABASE_URL is docker's Postgres while sign-in runs on the `dev`
    # branch, so set this to `dev`'s connection string, or deleting an account leaves its Neon
    # user behind and a first sign-in by code or Google skips removing a password set before
    # the address was proven (`app.routes.auth._proven`; production refuses the sign-in).
    neon_auth_database_url: str = ""

    # Where the caller's address comes from for the sign-in rate limits (`app.limits`). Empty
    # means the connection's peer. Behind a proxy, name a header the edge overwrites, never
    # X-Forwarded-For, whose left end the caller writes: on Render, `CF-Connecting-IP`.
    client_ip_header: str = ""

    # Trust JWTs signed by a local Ed25519 key as well, and serve `/api/dev/*` to mint them. For
    # backend tests, Playwright and local demos only; production refuses to start with it on.
    auth_dev_issuer: bool = False

    # Swap Neon Auth for the in-memory stand-in (`app.identity.StandIn`): any address, the code
    # is always 000000, and Google is a page the API serves. For tests and Playwright's sign-in
    # specs; production refuses to start with it on.
    auth_stand_in: bool = False

    # Local testing with real Gmail: every email Parley sends goes to this address instead of
    # the person it's for, with a line at the top naming who it was meant for. Everything else
    # is real: Gmail sends it, it threads, and a reply to it is read as that person's reply.
    # Production refuses to start with it set.
    send_redirect: str = ""

    # The `parley_session` cookie's `Secure` flag. Unset, it follows APP_URL: on for https, off
    # for http://localhost, where a browser wouldn't send a Secure cookie back. Production
    # refuses `false`.
    session_cookie_secure: bool | None = None

    # Origins besides APP_URL's that may send a request carrying `parley_session` (the CSRF
    # check in `app.auth.SessionCookies`), comma-separated: `http://parley.localhost` when the
    # web app is opened through the local proxy while APP_URL names localhost:8030.
    trusted_origins: Annotated[tuple[str, ...], NoDecode] = ()

    @field_validator("trusted_origins", mode="before")
    @classmethod
    def _origin_list(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(part.strip().rstrip("/") for part in value.split(",") if part.strip())
        return value

    @property
    def cookie_secure(self) -> bool:
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return self.app_url.startswith("https://")

    # The model provider. `fake` swaps both for the scripted FakeLLM, and `fake_providers`
    # swaps Gmail, People Data Labs, Findymail, MillionVerifier and Stripe for in-process fakes:
    # `true` for all five, or a comma-separated list of them (`make e2e-live` fakes everything
    # but `pdl`, so searches are real and nothing can be sent to a real person or charged).
    # The end-to-end stack (`make e2e`) runs with both; production refuses either.
    llm: LLMProvider = "anthropic"
    fake_providers: Annotated[frozenset[FakeProvider], NoDecode] = frozenset()
    # Per-role overrides of `llm`: chat (the Planner), source (the Sourcer), write (the Writer)
    # and calls (single structured calls: brief parsing, scoring, classification, summaries).
    llm_chat: LLMProvider | None = None
    llm_source: LLMProvider | None = None
    llm_write: LLMProvider | None = None
    llm_calls: LLMProvider | None = None

    anthropic_model: str = ANTHROPIC_MODEL
    gemini_model: str = GEMINI_MODEL

    @field_validator("fake_providers", mode="before")
    @classmethod
    def _fake_list(cls, value: object) -> object:
        if isinstance(value, bool):
            return frozenset(FAKE_PROVIDERS) if value else frozenset()
        if isinstance(value, str):
            text = value.strip().lower()
            if text in ("", "false", "0", "no", "off"):
                return frozenset()
            if text in ("true", "1", "yes", "on"):
                return frozenset(FAKE_PROVIDERS)
            return frozenset(part.strip() for part in text.split(",") if part.strip())
        return value

    def fakes(self, provider: FakeProvider) -> bool:
        """Whether `provider` is the in-process fake (`FAKE_PROVIDERS`)."""
        return provider in self.fake_providers

    @field_validator(
        "llm_chat",
        "llm_source",
        "llm_write",
        "llm_calls",
        "session_cookie_secure",
        "log_format",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    def provider_for(self, role: LLMRole) -> LLMProvider:
        """The provider a role uses: its override, else `llm`. `LLM=fake` makes every role fake,
        so tests and the end-to-end stack never reach a real model whatever `.env` says."""
        if self.llm == "fake":
            return "fake"
        override: LLMProvider | None = getattr(self, f"llm_{role}")
        return override or self.llm

    def providers(self) -> set[LLMProvider]:
        return {self.provider_for(role) for role in LLM_ROLES}

    # Tokens one recruiter's agent runs may spend per day, in their time zone, summed from the
    # `run.finished` activity rows. Past it, agent work pauses until tomorrow and the chat says
    # so (`.docs/agents.md` section 4.5).
    daily_tokens: int = Field(2_000_000, ge=1)
    # A chat thread's context is folded into a summary turn once its turns pass this many
    # tokens (estimated), keeping the newest `fold_keep` turns as they are.
    fold_tokens: int = Field(12_000, ge=200)
    fold_keep: int = Field(6, ge=2, le=40)

    # Temporal (`.docs/agents.md`): the dev server from docker compose locally, Temporal
    # Cloud in production, where TEMPORAL_API_KEY turns on TLS and API-key auth.
    temporal_address: str = "localhost:8036"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "parley"
    temporal_api_key: str = ""

    # Speeds up every wait a workflow makes: a sequence day lasts 86400 / TIME_SCALE seconds,
    # and grace periods, sourcing rounds and mailbox polls shrink the same way. `make e2e` uses
    # it so a sequence runs in seconds; production refuses anything but 1.
    time_scale: float = Field(1.0, ge=1.0)
    # How long an approved message waits before it goes, while Cancel still stops it.
    send_grace_seconds: float = Field(120.0, ge=0, le=86400)
    # How long a send waits before trying Gmail again after a failure worth retrying (rate
    # limit, Google down).
    send_retry_seconds: float = Field(300.0, gt=0, le=3600)
    # How often the mailbox workflow reads each connected Gmail for replies and bounces.
    mail_poll_seconds: float = Field(120.0, gt=0, le=3600)
    # How often a running search tops up its pipeline when nothing asks sooner.
    source_every_hours: float = Field(24.0, gt=0, le=24 * 7)
    # The worker starts any workflow that should be running and isn't (a start the API couldn't
    # deliver), as it starts and hourly (`app.reconcile`).
    reconcile_workflows: bool = True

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
        if make_url(self.database_url).host in LOCAL_HOSTS:
            errors.append("DATABASE_URL must point at the production database, not localhost")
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
        if self.send_redirect:
            errors.append("SEND_REDIRECT must be empty: it sends every email to one address")
        if self.auth_stand_in:
            errors.append(
                "AUTH_STAND_IN must be off: its code is always 000000, so anyone could sign in "
                "as any address"
            )
        if self.session_cookie_secure is False:
            errors.append("SESSION_COOKIE_SECURE must not be false: sessions are https only")
        if any(not o.startswith("https://") for o in self.trusted_origins):
            errors.append("TRUSTED_ORIGINS must all use https")
        providers = self.providers()
        if "fake" in providers:
            errors.append(
                "LLM and LLM_CHAT, LLM_SOURCE, LLM_WRITE, LLM_CALLS must be anthropic or gemini, "
                "not the scripted fake"
            )
        if "anthropic" in providers and not self.anthropic_api_key:
            errors.append("ANTHROPIC_API_KEY must be set: a role runs on Claude")
        if "gemini" in providers and not self.gemini_api_key:
            errors.append("GEMINI_API_KEY must be set: a role runs on Gemini")
        if self.fake_providers:
            errors.append("FAKE_PROVIDERS must be off")
        if self.time_scale != 1:
            errors.append("TIME_SCALE must be 1: it shortens every wait, sequence days included")
        if self.temporal_address.startswith(LOCAL_HOSTS):
            errors.append("TEMPORAL_ADDRESS must point at Temporal Cloud, not a local dev server")
        elif not self.temporal_api_key:
            errors.append("TEMPORAL_API_KEY must be set to reach Temporal Cloud")
        if not self.pdl_api_key:
            errors.append("PDL_API_KEY must be set: every search finds people on People Data Labs")
        if not self.millionverifier_api_key:
            errors.append(
                "MILLIONVERIFIER_API_KEY must be set: every email is verified before it's sent"
            )
        stripe_unset = [
            name.upper()
            for name in (
                "stripe_secret_key",
                "stripe_webhook_secret",
                "stripe_price_monthly",
                "stripe_price_annual",
            )
            if not getattr(self, name)
        ]
        if stripe_unset:
            errors.append(
                f"{', '.join(stripe_unset)} must be set: recruiters choose a plan through Stripe"
            )
        if not (self.google_client_id and self.google_client_secret):
            errors.append(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set: approved email is sent "
                "from the recruiter's Gmail"
            )
        if not self.storage_url.startswith(("r2://", "s3://")):
            errors.append(
                "STORAGE_URL must be r2://{bucket}: CVs and job descriptions don't belong on the "
                "server's disk"
            )
        elif not (self.r2_endpoint and self.r2_access_key_id and self.r2_secret_access_key):
            errors.append("R2_ENDPOINT, R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY must be set")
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
        if not self.client_ip_header:
            warnings.append(
                "CLIENT_IP_HEADER isn't set: behind a proxy the sign-in rate limits key on the "
                "proxy's address, so every visitor shares one limit"
            )
        if self.stripe_secret_key.startswith(("sk_test_", "rk_test_")):
            warnings.append(
                "STRIPE_SECRET_KEY is a test-mode key: recruiters can choose a plan with a test "
                "card, and nobody is charged"
            )
        if not self.findymail_api_key:
            warnings.append(
                "FINDYMAIL_API_KEY isn't set: Parley can't find email addresses, so the Writer "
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
