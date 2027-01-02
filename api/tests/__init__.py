"""The test environment, set when pytest first imports this package and so before conftest.py
or any test imports the app.

The suite runs against a real Postgres on the compose server (`TEST_DATABASE_URL`). Each run
gets a database of its own next to the one named there (`parley_run{pid}_test` for
`parley_test`), and the app under test is pointed at it through `DATABASE_URL`. Provider, LLM
and Sentry keys are blanked so a developer's `.env` can never make a test call a live service,
the LLM and providers are switched to their fakes, and the development issuer is on, so tests
sign in with locally minted tokens and nothing calls Neon Auth. Workflow timing, the token
limits and the log settings are pinned to their defaults, so a `.env` set up for local testing
(`TIME_SCALE`, say) can't change what the tests see.
"""

import os
import tempfile

from sqlalchemy import make_url

from app.settings import Settings

RUN_PREFIX = "parley_run"


def run_database_url(base: str, pid: int) -> str:
    """This run's own database, on the same server as `base`."""
    url = make_url(base).set(database=f"{RUN_PREFIX}{pid}_test")
    return url.render_as_string(hide_password=False)


def check_test_database(url: str, app_url: str) -> None:
    """Refuse to run against anything but a throwaway database: the suite drops the schema."""
    test, app = make_url(url), make_url(app_url)
    if not (test.database or "").endswith("_test"):
        raise SystemExit(
            f"TEST_DATABASE_URL must name a database ending in _test, not {test.database!r}."
        )
    if test.set(password=None) == app.set(password=None):
        raise SystemExit("TEST_DATABASE_URL points at the same database as DATABASE_URL.")


os.environ["ENVIRONMENT"] = "test"
os.environ["AUTH_DEV_ISSUER"] = "true"
os.environ["LLM"] = "fake"
os.environ["FAKE_PROVIDERS"] = "true"
# Local testing settings in .env must not reach the suite.
os.environ["SEND_REDIRECT"] = ""
# Uploaded files go to a throwaway folder, never the developer's api/.storage.
os.environ["STORAGE_URL"] = tempfile.mkdtemp(prefix="parley-test-storage-")
os.environ.update(
    dict.fromkeys(
        [
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "FINDYMAIL_API_KEY",
            "MILLIONVERIFIER_API_KEY",
            "PDL_API_KEY",
            "SENTRY_DSN",
            "STRIPE_SECRET_KEY",
            "STRIPE_WEBHOOK_SECRET",
            "STRIPE_PRICE_MONTHLY",
            "STRIPE_PRICE_ANNUAL",
        ],
        "",
    )
)
# Nor change how long workflows wait, the token limits or the logs: each of these is pinned to
# its default, as `scripts/e2e.sh` pins its own values.
os.environ.update(
    {
        name.upper(): str(Settings.model_fields[name].default)
        for name in (
            "time_scale",
            "send_grace_seconds",
            "send_retry_seconds",
            "mail_poll_seconds",
            "source_every_hours",
            "reconcile_workflows",
            "daily_tokens",
            "fold_tokens",
            "fold_keep",
            "auth_stand_in",
            "log_level",
        )
    }
)
# Blank means unset: the cookie's Secure flag follows APP_URL, and logs are text outside
# production.
os.environ.update(dict.fromkeys(["SESSION_COOKIE_SECURE", "LOG_FORMAT"], ""))
# Nor reach the Neon branch's own tables, or inherit the origins and proxy header it trusts.
os.environ.update(
    dict.fromkeys(["NEON_AUTH_DATABASE_URL", "TRUSTED_ORIGINS", "CLIENT_IP_HEADER"], "")
)

BASE_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or Settings().test_database_url
TEST_DATABASE_URL = run_database_url(BASE_TEST_DATABASE_URL, os.getpid())
check_test_database(
    BASE_TEST_DATABASE_URL, os.environ.get("DATABASE_URL") or Settings().database_url
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
