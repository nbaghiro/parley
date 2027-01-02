import inspect
import ssl
from pathlib import Path

import asyncpg
import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.settings import DEV_SECRET_KEY, NEON_DEV_AUTH_URL, Settings, engine_options
from tests.helpers import production


def test_local_defaults_are_accepted() -> None:
    assert Settings(environment="local").production_errors() == []


def test_production_with_real_values_is_accepted() -> None:
    assert production().production_errors() == []


def test_production_refuses_the_development_secret() -> None:
    errors = production(secret_key=DEV_SECRET_KEY).production_errors()
    assert any("SECRET_KEY" in e for e in errors)


def test_production_refuses_a_local_database() -> None:
    for url in (Settings(_env_file=None).database_url, "postgresql+asyncpg://p:p@127.0.0.1/db"):
        errors = production(database_url=url).production_errors()
        assert any("DATABASE_URL" in e for e in errors), url


def test_production_without_a_client_ip_header_starts_with_a_warning() -> None:
    s = production(client_ip_header="")
    assert s.production_errors() == []
    assert any("CLIENT_IP_HEADER" in w for w in s.production_warnings())
    assert not any("CLIENT_IP_HEADER" in w for w in production().production_warnings())


def test_a_blank_optional_setting_is_unset() -> None:
    s = Settings(_env_file=None, session_cookie_secure="", log_format="", llm_chat="")
    assert (s.session_cookie_secure, s.log_format, s.llm_chat) == (None, None, None)


def test_production_refuses_a_short_secret() -> None:
    errors = production(secret_key="short").production_errors()
    assert any("SECRET_KEY" in e for e in errors)


def test_production_refuses_plain_http() -> None:
    errors = production(app_url="http://parley.example", api_url="http://api").production_errors()
    assert len(errors) == 2


def test_production_refuses_the_dev_branch_auth() -> None:
    # Left unset, NEON_AUTH_URL falls back to the dev branch, whose sign-ups must never sign in
    # to production.
    unset = Settings.model_validate(
        {k: v for k, v in production().model_dump().items() if k != "neon_auth_url"}
    )
    assert unset.neon_auth_url == NEON_DEV_AUTH_URL
    assert any("NEON_AUTH_URL" in e for e in unset.production_errors())
    errors = production(neon_auth_url=NEON_DEV_AUTH_URL + "/").production_errors()
    assert any("NEON_AUTH_URL" in e for e in errors)


def test_defaults_use_the_parley_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AUTH_DEV_ISSUER", "LLM", "FAKE_PROVIDERS"):
        monkeypatch.delenv(name, raising=False)
    s = Settings(_env_file=None)
    assert ":8032/" in s.database_url
    assert s.app_url == "http://localhost:8030"
    assert s.api_url == "http://localhost:8031"
    assert s.neon_auth_url.startswith("https://ep-lingering-pine-")
    assert s.auth_dev_issuer is False
    assert s.llm == "anthropic"


def test_a_blank_secret_key_falls_back_to_the_development_key() -> None:
    assert Settings(_env_file=None, secret_key="").secret_key == DEV_SECRET_KEY
    errors = production(secret_key="").production_errors()
    assert any("SECRET_KEY" in e for e in errors)


def test_production_refuses_the_dev_issuer_and_fakes() -> None:
    errors = production(auth_dev_issuer="true", llm="fake", fake_providers="true")
    found = errors.production_errors()
    assert any("AUTH_DEV_ISSUER" in e for e in found)
    assert any("LLM" in e for e in found)
    assert any("FAKE_PROVIDERS" in e for e in found)


def test_env_is_accepted_as_the_environment_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("ENV", "production")
    assert Settings(_env_file=None).environment == "production"


def test_production_refuses_to_send_unverified_or_without_gmail() -> None:
    found = production(
        millionverifier_api_key="",
        google_client_id="",
        google_client_secret="",
        pdl_api_key="",
    ).production_errors()
    assert any("MILLIONVERIFIER_API_KEY" in e for e in found)
    assert any("PDL_API_KEY" in e for e in found)
    assert any("GOOGLE_CLIENT_ID" in e for e in found)
    assert production(google_client_secret="").production_errors() != []


def test_production_refuses_to_start_without_stripe() -> None:
    found = production(stripe_secret_key="", stripe_price_annual="").production_errors()
    assert any("STRIPE_SECRET_KEY, STRIPE_PRICE_ANNUAL must be set" in e for e in found)
    assert production(stripe_webhook_secret="").production_errors() != []
    assert production(stripe_price_monthly="").production_errors() != []


def test_production_on_a_stripe_test_key_starts_with_a_warning() -> None:
    s = production(stripe_secret_key="rk_test_placeholder")
    assert s.production_errors() == []
    assert any("test-mode key" in w for w in s.production_warnings())


def test_production_without_findymail_starts_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    s = production(findymail_api_key="")
    assert s.production_errors() == []
    assert any("FINDYMAIL_API_KEY" in w for w in s.production_warnings())
    with caplog.at_level("WARNING", logger="parley.settings"):
        s.refuse_unsafe("API")
    assert "FINDYMAIL_API_KEY" in caplog.text
    assert Settings(environment="local").production_warnings() == []


def test_refuse_unsafe_raises_for_the_worker_too() -> None:
    with pytest.raises(RuntimeError, match="worker"):
        production(millionverifier_api_key="").refuse_unsafe("worker")


def test_production_refuses_a_time_scale_and_a_local_temporal() -> None:
    errors = production(time_scale="8640").production_errors()
    assert any("TIME_SCALE" in e for e in errors)
    errors = production(temporal_address="localhost:8036").production_errors()
    assert any("TEMPORAL_ADDRESS" in e for e in errors)
    errors = production(temporal_api_key="").production_errors()
    assert any("TEMPORAL_API_KEY" in e for e in errors)


def test_production_needs_r2_storage() -> None:
    assert any("STORAGE_URL" in e for e in production(storage_url=".storage").production_errors())
    missing = production(r2_secret_access_key="").production_errors()
    assert any("R2_SECRET_ACCESS_KEY" in e for e in missing)
    assert production().production_errors() == []


def test_fake_providers_takes_all_none_or_a_list() -> None:
    assert Settings(fake_providers="true").fake_providers == {
        "gmail",
        "pdl",
        "findymail",
        "millionverifier",
        "stripe",
    }
    assert Settings(fake_providers="").fake_providers == set()
    live = Settings(fake_providers="gmail, findymail,millionverifier")
    assert live.fakes("gmail")
    assert not live.fakes("pdl")
    with pytest.raises(ValidationError, match="fake_providers"):
        Settings(fake_providers="gmail,apollo")


def test_production_refuses_the_stand_in() -> None:
    errors = production(auth_stand_in="true").production_errors()
    assert any("AUTH_STAND_IN" in e for e in errors)


def test_production_refuses_an_insecure_session_cookie() -> None:
    errors = production(session_cookie_secure="false").production_errors()
    assert any("SESSION_COOKIE_SECURE" in e for e in errors)


def test_production_refuses_plain_http_trusted_origins() -> None:
    errors = production(trusted_origins="http://parley.example").production_errors()
    assert any("TRUSTED_ORIGINS" in e for e in errors)
    assert production(trusted_origins="https://www.parley.example").production_errors() == []


def test_the_cookie_is_secure_on_https_unless_told_otherwise() -> None:
    assert Settings(app_url="https://parley.example").cookie_secure is True
    assert Settings(app_url="http://localhost:8030").cookie_secure is False
    assert Settings(app_url="http://localhost:8030", session_cookie_secure="true").cookie_secure


def test_trusted_origins_are_a_comma_separated_list() -> None:
    parsed = Settings(trusted_origins="http://parley.localhost/, https://a.example")
    assert parsed.trusted_origins == ("http://parley.localhost", "https://a.example")


def test_production_refuses_a_send_redirect() -> None:
    errors = production(send_redirect="tester@example.com").production_errors()
    assert any("SEND_REDIRECT" in e for e in errors)


def test_neons_connection_string_is_rewritten_for_asyncpg() -> None:
    neon = "postgresql://u:p%40ss@ep-x.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    expected = "postgresql+asyncpg://u:p%40ss@ep-x.us-east-2.aws.neon.tech/neondb?ssl=require"
    s = Settings(database_url=neon, test_database_url=neon, neon_auth_database_url=neon)
    assert s.database_url == expected
    assert s.test_database_url == expected
    assert s.neon_auth_database_url == expected
    assert Settings(database_url="postgres://u:p@h/db").database_url == (
        "postgresql+asyncpg://u:p@h/db"
    )
    ready = "postgresql+asyncpg://u:p@h/db?ssl=verify-full"
    assert Settings(database_url=ready).database_url == ready
    assert Settings(neon_auth_database_url="").neon_auth_database_url == ""


def _connect_keywords(url: str) -> set[str]:
    """The keywords SQLAlchemy's asyncpg dialect hands `asyncpg.connect` from the URL's query
    (it passes each one through), less the one its adapter takes itself."""
    return set(make_url(url).query) - {"prepared_statement_cache_size"}


@pytest.mark.parametrize(
    "neon",
    [
        "postgresql://u:pw@h/neondb?sslmode=verify-full&sslrootcert=system",
        "postgresql://u:pw@h/neondb?sslmode=require&channel_binding=require",
        "postgresql://u:pw@h/neondb?sslmode=verify-full&target_session_attrs=read-write",
    ],
)
def test_every_option_left_in_the_url_is_one_asyncpg_connect_takes(neon: str) -> None:
    url = Settings(database_url=neon).database_url
    assert _connect_keywords(url) <= set(inspect.signature(asyncpg.connect).parameters)


async def _asyncpg_ssl(url: str, monkeypatch: pytest.MonkeyPatch, home: Path) -> object:
    """Connect with the engine's arguments for `url`, in a container with no `~/.postgresql`
    and no `PGSSLROOTCERT`, as the API's image is, to a local port nothing listens on. asyncpg
    reads its TLS settings before it opens the socket, so a refused connection means they were
    accepted, where a setting it can't use raises `ClientConfigurationError` first."""
    monkeypatch.setenv("HOME", str(home))
    for name in ("PGSSLROOTCERT", "PGSSLCRL", "PGSSLMODE"):
        monkeypatch.delenv(name, raising=False)
    local = make_url(Settings(database_url=url).database_url).set(host="127.0.0.1", port=9)
    options = engine_options(local.render_as_string(hide_password=False))
    engine = create_async_engine(**options)
    _, params = engine.dialect.create_connect_args(engine.url)
    params |= options["connect_args"]
    with pytest.raises(ConnectionRefusedError):
        await asyncpg.connect(**params, timeout=5)
    return params.get("ssl")


async def test_neons_default_url_connects_with_tls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mode = await _asyncpg_ssl(
        "postgresql://u:pw@h/neondb?sslmode=require&channel_binding=require", monkeypatch, tmp_path
    )
    assert mode == "require"


@pytest.mark.parametrize(
    "neon",
    [
        "postgresql://u:pw@h/neondb?sslmode=verify-full&sslrootcert=system",
        "postgresql://u:pw@h/neondb?sslmode=verify-full&channel_binding=require",
    ],
)
async def test_verify_full_checks_the_system_certificates_and_the_hostname(
    neon: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    context = await _asyncpg_ssl(neon, monkeypatch, tmp_path)
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    paths = ssl.get_default_verify_paths()
    folder = Path(paths.capath) if paths.capath else None
    assert context.cert_store_stats()["x509_ca"] > 0 or (
        folder is not None and folder.is_dir() and any(folder.iterdir())
    )


async def test_verify_ca_checks_the_chain_but_not_the_hostname(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    context = await _asyncpg_ssl(
        "postgresql://u:pw@h/neondb?sslmode=verify-ca", monkeypatch, tmp_path
    )
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert not context.check_hostname


@pytest.mark.parametrize(
    ("query", "named"),
    [
        ("sslmode=verify-full&sslrootcert=/etc/ssl/neon.pem", "sslrootcert"),
        ("sslmode=require&options=endpoint%3Dep-x", "options"),
        ("application_name=parley&sslmode=require", "application_name"),
        ("sslmode=require&sslcert=a.pem&sslkey=a.key", "sslcert, sslkey"),
    ],
)
def test_a_libpq_option_asyncpg_doesnt_take_is_refused_by_name(query: str, named: str) -> None:
    with pytest.raises(ValidationError) as refused:
        Settings(database_url=f"postgresql://u:pw@h/neondb?{query}")
    assert f"The database URL has {named}, which asyncpg doesn't take." in str(refused.value)
