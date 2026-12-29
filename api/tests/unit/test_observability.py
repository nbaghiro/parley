"""Structured logs, request ids and error reporting (`app.observability`, plan section 13, M6)."""

import base64
import io
import json
import logging
import sys
import uuid
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import respx
import sentry_sdk
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport
from sqlalchemy import create_engine, text

from app import observability
from app.main import create_app
from app.outreach import unsubscribe_token
from app.providers import millionverifier, pdl
from app.settings import Settings
from tests.conftest import MakeUser

if TYPE_CHECKING:
    from sentry_sdk._types import Event


def record(message: str = "hello", **extra: object) -> logging.LogRecord:
    r = logging.LogRecord("parley.test", logging.INFO, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(r, key, value)
    observability.ContextFilter().filter(r)
    return r


def test_json_lines_carry_the_fields_and_the_extras() -> None:
    line = json.loads(observability.JsonFormatter().format(record(job="send", handled=3)))
    assert line["level"] == "info"
    assert line["logger"] == "parley.test"
    assert line["message"] == "hello"
    assert line["job"] == "send"
    assert line["handled"] == 3
    assert "ts" in line
    assert "process" in line
    assert "request_id" not in line


def test_json_lines_carry_the_traceback() -> None:
    try:
        raise ValueError("broken")
    except ValueError:
        r = logging.LogRecord(
            "parley.test", logging.ERROR, __file__, 1, "failed", None, sys.exc_info()
        )
    line = json.loads(observability.JsonFormatter().format(r))
    assert "ValueError: broken" in line["error"]


def test_production_logs_json_by_default() -> None:
    assert observability.log_format(Settings(environment="production")) == "json"
    assert observability.log_format(Settings(environment="local")) == "text"
    assert observability.log_format(Settings(environment="local", log_format="json")) == "json"


def test_no_dsn_reports_nothing() -> None:
    assert observability.configure_errors("api", Settings(sentry_dsn="")) is False


def test_production_warns_without_error_reporting() -> None:
    warnings = Settings(environment="production").production_warnings()
    assert any("SENTRY_DSN" in w for w in warnings)


def test_render_sets_the_release(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "deadbeef")
    assert Settings().release == "deadbeef"


@pytest.fixture
def broken_app() -> FastAPI:
    app = create_app()

    @app.get("/api/boom")
    async def boom() -> None:
        raise RuntimeError("something broke")

    return app


async def test_every_response_carries_a_request_id(broken_app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=broken_app), base_url="http://t") as c:
        fresh = await c.get("/api/health")
        assert len(fresh.headers["x-request-id"]) == 32
        given = await c.get("/api/health", headers={"X-Request-ID": "req-from-the-proxy-1"})
        assert given.headers["x-request-id"] == "req-from-the-proxy-1"
        odd = await c.get("/api/health", headers={"X-Request-ID": "bad id\n"})
        assert odd.headers["x-request-id"] != "bad id\n"


async def test_an_unhandled_error_is_a_500_with_the_request_id(
    broken_app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    transport = ASGITransport(app=broken_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        with caplog.at_level(logging.INFO):
            r = await c.get("/api/boom", headers={"X-Request-ID": "trace-me-12345"})
    assert r.status_code == 500
    assert r.json() == {
        "detail": {"code": "internal_error", "message": observability.INTERNAL_ERROR},
        "request_id": "trace-me-12345",
    }
    errors = [x for x in caplog.records if x.name == "parley.errors"]
    assert errors
    assert errors[0].exc_info is not None
    requests = [x for x in caplog.records if x.name == "parley.request"]
    assert requests
    assert getattr(requests[-1], "status", None) == 500
    assert getattr(requests[-1], "route", None) == "/api/boom"
    assert getattr(requests[-1], "request_id", None) == "trace-me-12345"


class Recorder:
    """What Sentry would send, kept in memory instead of going over the network."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def transport(self) -> type[Transport]:
        events = self.events

        class Keep(Transport):
            def capture_envelope(self, envelope: Envelope) -> None:
                for item in envelope.items:
                    if item.type == "event":
                        events.append(json.loads(item.payload.get_bytes()))

        return Keep


# Put together at run time: Sentry sends the source lines around each frame, and the address
# written out whole in this file would show up there rather than in the query's data.
ADDRESS = "-".join(["priya", "natarajan"]) + "@" + "example.com"


def _query_then_error() -> None:
    """A parameterised query with a candidate's address, then an error log, as a route might."""
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.execute(text("select :email as email"), {"email": ADDRESS}).all()
    engine.dispose()
    logging.getLogger("parley.test").error("something went wrong")


@pytest.fixture
def real_sentry(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorder]:
    """The real `sentry_sdk.init`, sending to a `Recorder`; switched off again afterwards."""
    real_init = sentry_sdk.init
    recorder = Recorder()

    def init(**options: Any) -> None:
        real_init(**options, transport=recorder.transport())

    def forget() -> None:
        for scope in (sentry_sdk.get_global_scope(), sentry_sdk.get_isolation_scope()):
            scope.clear_breadcrumbs()
        sentry_sdk.get_current_scope().clear_breadcrumbs()

    forget()
    monkeypatch.setattr(sentry_sdk, "init", init)
    yield recorder
    sentry_sdk.flush()
    real_init(dsn=None)
    forget()


def _sent(recorder: Recorder) -> str:
    sentry_sdk.flush()
    errors = [e for e in recorder.events if e.get("level") == "error"]
    assert errors, "the error log should have reached Sentry"
    return json.dumps(errors[-1])


def test_sentry_by_default_would_send_query_parameters(real_sentry: Recorder) -> None:
    """The check below means something: without our settings the address does leak."""
    sentry_sdk.init(
        dsn="https://key@sentry.example/1",
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
    )
    _query_then_error()
    assert ADDRESS in _sent(real_sentry)


def test_errors_reach_sentry_without_query_parameters(real_sentry: Recorder) -> None:
    settings = Settings(sentry_dsn="https://key@sentry.example/1", environment="local")
    assert observability.configure_errors("api", settings) is True
    _query_then_error()
    sent = _sent(real_sentry)
    assert "something went wrong" in sent
    # The statement is there (placeholders only), the value isn't.
    assert "select ? as email" in sent or "select :email as email" in sent
    assert ADDRESS not in sent
    assert "db.params" not in sent


def test_query_breadcrumbs_lose_their_values_whatever_the_settings() -> None:
    crumb = {
        "category": "query",
        "message": "select $1",
        "data": {"db.params": ["priya@example.com"], "db.paramstyle": "numeric", "db.system": "pg"},
    }
    assert observability.private_breadcrumb(crumb, None)["data"] == {"db.system": "pg"}
    other = {"category": "http", "data": {"url": "/api/health"}}
    assert observability.private_breadcrumb(other, None) == other


def test_private_settings_cover_queries_and_the_model() -> None:
    assert observability.PRIVATE["database_query_data"] is False
    assert observability.PRIVATE["gen_ai"] == {"inputs": False, "outputs": False}
    assert observability.PRIVATE["url_query_params"] == {"mode": "off"}


@pytest.fixture
def json_stdout() -> Iterator[io.StringIO]:
    """Our handler writing JSON lines to a stdout we can read, taken off again afterwards."""
    stdout = io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "stdout", stdout)
        observability.configure_logging("api", Settings(log_format="json", log_level="INFO"))
    yield stdout
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, observability.StdoutHandler):
            root.removeHandler(handler)


async def test_an_unsubscribe_click_logs_and_reports_no_token_or_address(
    client: AsyncClient,
    make_user: MakeUser,
    json_stdout: io.StringIO,
    real_sentry: Recorder,
) -> None:
    """The `/u/<token>` path holds a working token and, base64 encoded, the candidate's address.
    Neither may reach stdout or Sentry: the request line names the route template instead."""
    settings = Settings(sentry_dsn="https://key@sentry.example/1", environment="local")
    assert observability.configure_errors("api", settings) is True
    user = await make_user()
    token = unsubscribe_token(user.id, uuid.uuid4(), ADDRESS)
    encoded = token.split(".")[0]
    assert ADDRESS in base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()

    page = await client.get(f"/u/{token}")
    assert page.status_code == 200
    one_click = await client.post(f"/u/{token}")
    assert one_click.status_code == 200
    logging.getLogger("parley.test").error("something went wrong after %s", f"/u/{token}")

    out = json_stdout.getvalue()
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    requests = [x for x in lines if x.get("message") == "request"]
    assert len(requests) == 2
    assert {x["path"] for x in requests} == {"/u/{token}"}
    assert {x["route"] for x in requests} == {"/u/{token}"}
    assert token not in out
    assert encoded not in out
    assert ADDRESS not in out

    sent = _sent(real_sentry)
    assert "/u/{token}" in sent
    assert token not in sent
    assert encoded not in sent
    assert ADDRESS not in sent


def test_safe_path_hides_the_unsubscribe_token() -> None:
    assert observability.safe_path("/u/abc.def") == "/u/{token}"
    assert observability.safe_path("/api/health") == "/api/health"
    assert observability.safe_path("/api/u/x") == "/api/u/x"
    assert observability.safe_path("/api/files/raw/abc.def") == "/api/files/raw/{token}"


def test_events_lose_the_unsubscribe_token_from_url_transaction_and_breadcrumbs() -> None:
    event: Event = {
        "request": {"url": "https://api.example/u/abc.def", "method": "GET"},
        "transaction": "/u/abc.def",
        "logentry": {"message": "failed on %s", "params": ["/u/abc.def"]},
        "breadcrumbs": {
            "values": [
                {"category": "parley.request", "message": "request", "data": {"path": "/u/abc"}}
            ]
        },
    }
    cleaned = json.dumps(observability.private_event(event, None))
    assert "abc" not in cleaned
    assert "https://api.example/u/{token}" in cleaned


def test_the_google_verifier_never_reaches_a_log_line() -> None:
    """httpx logs every URL it fetches, and finishing Google fetches one with Neon's verifier."""
    record = logging.LogRecord(
        "httpx",
        logging.INFO,
        __file__,
        1,
        'HTTP Request: GET %s "HTTP/1.1 200 OK"',
        ("https://neon.example/auth/get-session?neon_auth_session_verifier=s3cr3t-v",),
        None,
    )
    for formatter in (observability.JsonFormatter(), observability.TextFormatter()):
        line = formatter.format(record)
        assert "s3cr3t-v" not in line
        assert "neon_auth_session_verifier={redacted}" in line


async def test_provider_requests_log_neither_the_key_nor_the_candidate(
    json_stdout: io.StringIO, caplog: pytest.LogCaptureFixture
) -> None:
    """MillionVerifier takes its key and the address in the query string, and PDL's enrich the
    candidate's address, profile and name. httpx would log those URLs at INFO."""
    caplog.set_level(logging.DEBUG)
    with respx.mock:
        respx.get(millionverifier.BASE).mock(
            return_value=httpx.Response(200, json={"result": "ok", "error": ""})
        )
        respx.get(f"{pdl.BASE}/person/enrich").mock(return_value=httpx.Response(404))
        await millionverifier.MillionVerifierProvider("mv-s3cr3t-key").verify(ADDRESS)
        await pdl.PDLProvider("pdl-s3cr3t-key").enrich(
            email=ADDRESS,
            linkedin="linkedin.com/in/rosa-mendez",
            name="Rosa Mendez",
            company="Acme",
        )
    logged = "\n".join(r.getMessage() for r in caplog.records) + json_stdout.getvalue()
    for secret in ("mv-s3cr3t-key", "pdl-s3cr3t-key", ADDRESS, "rosa-mendez", "Rosa"):
        assert secret not in logged


def test_log_lines_lose_query_credentials_and_addresses() -> None:
    url = (
        f"https://api.millionverifier.com/api/v3/?api=mv-s3cr3t-key&email={ADDRESS}&timeout=10 "
        "https://api.example/enrich?profile=linkedin.com%2Fin%2Frosa&email=rosa%40example.org"
    )
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "GET %s", (url,), None)
    for formatter in (observability.JsonFormatter(), observability.TextFormatter()):
        line = formatter.format(record)
        for secret in ("mv-s3cr3t-key", ADDRESS, "rosa%40example.org", "linkedin.com%2Fin%2Frosa"):
            assert secret not in line
        assert "api={redacted}" in line
        assert "timeout=10" in line
    note = logging.LogRecord(
        "parley.test", logging.WARNING, __file__, 1, "bounced for %s", (ADDRESS,), None
    )
    assert ADDRESS not in observability.JsonFormatter().format(note)
