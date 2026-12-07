"""Structured logs and error reporting (plan section 13, M6), for the API and the worker.

**Logs.** `configure_logging(process)` sends every log record to stdout, one per line. With
`LOG_FORMAT=json` (the default in production) each line is a JSON object: `ts`, `level`,
`logger`, `message`, `process` (`api` or `worker`), the request's `request_id` and the signed-in
`user_id` when there is one, anything passed in `extra=`, and `error` with the traceback for an
exception. Locally the default is plain text. Render keeps stdout, so nothing else is needed to
read them.

**Requests.** `RequestLog` gives every API request an id (the caller's `X-Request-ID` when it's
a sensible value, otherwise a new one), returns it in the `X-Request-ID` header, and logs one
`request` line when the request finishes: method, path, route template, status, duration and
the recruiter. The health check logs at debug level so polling doesn't fill the logs. A path that
carries a secret is never logged as it came in: the unsubscribe link `/u/<token>` holds a working
token and, base64 encoded, the candidate's address, so it's written as `/u/{token}` (`safe_path`),
and a signed file link `/api/files/raw/<token>` as `/api/files/raw/{token}`,
in the request line and the error line. Both log formatters and Sentry's `before_send` and
`before_breadcrumb` also replace any `/u/<token>` found in a message, an extra or a URL, so a
line from another library (httpx, uvicorn) can't carry one out either. The same goes for the
`neon_auth_session_verifier` in the URL the API fetches to finish a Google sign-in.

**Errors.** An exception no route handles becomes a 500 with the usual `{code, message}` body
plus the `request_id`, so the recruiter can quote it, and is logged with its traceback. With
`SENTRY_DSN` set, every log record at error level (with its traceback and the request's id and
recruiter as tags) is also sent to Sentry, along with uncaught exceptions; without it nothing
leaves the process. Request bodies, cookies, query strings, user details, local variables, SQL
query parameters and the model's inputs and outputs are never sent (`PRIVATE`), so candidates'
names, addresses and message text stay out of the reports. A query's statement is sent with
the error's breadcrumbs; it holds placeholders, not values.
"""

import json
import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.settings import Settings, get_settings

log = logging.getLogger("parley.request")

INTERNAL_ERROR = "Parley couldn't finish that request. Try again in a minute."
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,100}$")
# Attributes every LogRecord has; anything else on a record came from `extra=`.
# Paths whose tail is a secret: the unsubscribe token (app.outreach.unsubscribe_token) and a
# signed link to a stored file (app.providers.storage, served by /api/files/raw).
_SECRET_PATH = re.compile(r"^(/u|/api/files/raw)/[^/?#]+")
_ANY_SECRET_PATH = re.compile(r"(/u|/api/files/raw)/[^/?#\s\"'<>]+")
# Query parameters that carry a credential: the one-use verifier Neon hands back after Google,
# which httpx's request log line would otherwise print with the URL.
_SECRET_QUERY = re.compile(r"(neon_auth_session_verifier)=[^&#\s\"'<>]+")
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}
# Ours, written under their own names above, and uvicorn's terminal-colour copy of the message.
_SKIP = {"process_name", "request_id", "user_id", "color_message"}


@dataclass
class RequestContext:
    request_id: str
    user_id: str | None = None


_context: ContextVar[RequestContext | None] = ContextVar("parley_request", default=None)
_process: str = "app"


def safe_path(path: str) -> str:
    """The path with any secret in it replaced by its placeholder, safe to log or report."""
    return _SECRET_PATH.sub(r"\1/{token}", path)


def _scrub(text: Any) -> Any:
    """`safe_path` applied anywhere inside a string, such as a URL or a log message."""
    if not isinstance(text, str):
        return text
    # Anywhere, not only at the start: a URL has its host in front. Redacting a `/u/` segment of
    # some other path too costs nothing.
    return _SECRET_QUERY.sub(r"\1={redacted}", _ANY_SECRET_PATH.sub(r"\1/{token}", text))


def current() -> RequestContext | None:
    return _context.get()


def set_user(user_id: uuid.UUID) -> None:
    """Called by sign-in once the recruiter is known, so the request's logs name them."""
    ctx = _context.get()
    if ctx is not None:
        ctx.user_id = str(user_id)
    try:
        import sentry_sdk

        if sentry_sdk.is_initialized():
            sentry_sdk.set_user({"id": str(user_id)})
    except ImportError:  # pragma: no cover - sentry-sdk is a dependency
        pass


class ContextFilter(logging.Filter):
    """Puts the process, request id and recruiter on every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _context.get()
        record.process_name = _process
        record.request_id = ctx.request_id if ctx else None
        record.user_id = ctx.user_id if ctx else None
        return True


_factory_installed = False


def _install_record_factory() -> None:
    """Every record gets the process, request id and recruiter when it's created, so any handler
    (ours, Sentry's, pytest's) sees them."""
    global _factory_installed
    if _factory_installed:
        return
    base = logging.getLogRecordFactory()
    stamp = ContextFilter()

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = base(*args, **kwargs)
        stamp.filter(record)
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": _scrub(record.getMessage()),
            "process": getattr(record, "process_name", _process),
        }
        for key in ("request_id", "user_id"):
            value = getattr(record, key, None)
            if value:
                out[key] = value
        for key, value in vars(record).items():
            if key in _STANDARD or key in out or key in _SKIP:
                continue
            out[key] = _scrub(value)
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info)
        elif record.exc_text:
            out["error"] = record.exc_text
        return json.dumps(out, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        line = _scrub(super().format(record))
        request_id = getattr(record, "request_id", None)
        return f"{line} [{request_id}]" if request_id else line


def log_format(settings: Settings) -> str:
    if settings.log_format is not None:
        return settings.log_format
    return "json" if settings.environment == "production" else "text"


def configure_logging(process: str, settings: Settings | None = None) -> None:
    """Send every record to stdout in the configured format. Safe to call more than once."""
    global _process
    settings = settings or get_settings()
    _process = process
    _install_record_factory()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if log_format(settings) == "json" else TextFormatter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_parley", False):
            root.removeHandler(existing)
    handler._parley = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    # uvicorn's own loggers go through ours, so they're JSON too. Its access log repeats what
    # RequestLog writes with less in it, so it's off.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True


if TYPE_CHECKING:
    from sentry_sdk._types import DataCollectionUserOptions, Event

# What Sentry may collect. The SQLAlchemy, asyncpg and Anthropic integrations switch on by
# themselves, and by default they record query parameters and model inputs and outputs, which
# hold candidates' names, addresses and message text. So none of that is collected, nor request
# bodies, cookies, query strings, user details or local variables.
PRIVATE: "DataCollectionUserOptions" = {
    "user_info": False,
    "http_bodies": [],
    "cookies": {"mode": "off"},
    "url_query_params": {"mode": "off"},
    "database_query_data": False,
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "graphql": {"document": False, "variables": False},
    "queues": False,
    "stack_frame_variables": False,
}

# Breadcrumb data keys that can carry a query's values, dropped even if a setting above changes.
_QUERY_DATA = ("db.params", "db.paramstyle", "db.cursor")


def private_breadcrumb(crumb: dict[str, Any], hint: dict[str, Any] | None) -> dict[str, Any]:
    """Keep a query's statement (it has placeholders, not values) and drop anything else, and
    take any unsubscribe token out of the crumb's message and data."""
    if crumb.get("category") == "query" and isinstance(crumb.get("data"), dict):
        crumb["data"] = {k: v for k, v in crumb["data"].items() if k not in _QUERY_DATA}
    if "message" in crumb:
        crumb["message"] = _scrub(crumb["message"])
    if isinstance(crumb.get("data"), dict):
        crumb["data"] = {k: _scrub(v) for k, v in crumb["data"].items()}
    return crumb


def private_event(event: "Event", hint: dict[str, Any] | None) -> "Event":
    """Take any unsubscribe token out of the event before it's sent: the request's URL, the
    transaction name, the message and the breadcrumbs (which `private_breadcrumb` already
    cleaned when they were recorded, checked again here in case one came another way)."""
    _scrub_event(cast(dict[str, Any], event))
    return event


def _scrub_event(event: dict[str, Any]) -> None:
    request = event.get("request")
    if isinstance(request, dict):
        for key in ("url", "query_string"):
            if key in request:
                request[key] = _scrub(request[key])
    if "transaction" in event:
        event["transaction"] = _scrub(event["transaction"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        for key in ("message", "formatted"):
            if key in logentry:
                logentry[key] = _scrub(logentry[key])
        if isinstance(logentry.get("params"), list):
            logentry["params"] = [_scrub(p) for p in logentry["params"]]
    if "message" in event:
        event["message"] = _scrub(event["message"])
    crumbs = event.get("breadcrumbs")
    values = crumbs.get("values") if isinstance(crumbs, dict) else crumbs
    if isinstance(values, list):
        for crumb in values:
            if isinstance(crumb, dict):
                private_breadcrumb(crumb, None)
    extra = event.get("extra")
    if isinstance(extra, dict):
        event["extra"] = {k: _scrub(v) for k, v in extra.items()}


def configure_errors(process: str, settings: Settings | None = None) -> bool:
    """Start reporting errors to Sentry when `SENTRY_DSN` is set. Returns whether it did."""
    settings = settings or get_settings()
    if not settings.sentry_dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.environment,
        release=settings.release or None,
        server_name=process,
        data_collection=PRIVATE,
        before_breadcrumb=private_breadcrumb,
        before_send=private_event,
        traces_sample_rate=0.0,
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
    )
    sentry_sdk.set_tag("process", process)
    return True


def _request_id(scope: Scope) -> str:
    for name, value in scope.get("headers") or []:
        if name == b"x-request-id":
            text = str(value.decode("latin-1"))
            if _REQUEST_ID.match(text):
                return text
    return uuid.uuid4().hex


class RequestLog:
    """Pure ASGI middleware (it doesn't buffer, so the chat stream still streams)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        ctx = RequestContext(_request_id(scope))
        _context.set(ctx)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", ctx.request_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            route = scope.get("route")
            path = scope.get("path", "")
            log.log(
                logging.DEBUG if path == "/api/health" else logging.INFO,
                "request",
                extra={
                    "method": scope.get("method"),
                    "path": safe_path(path),
                    "route": getattr(route, "path", None),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )


async def internal_error(request: Request, exc: Exception) -> JSONResponse:
    """A 500 with the usual body and the request's id, instead of Starlette's plain text."""
    ctx = _context.get()
    request_id = ctx.request_id if ctx else None
    logging.getLogger("parley.errors").error(
        "unhandled error on %s %s",
        request.method,
        safe_path(request.url.path),
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    headers = {"X-Request-ID": request_id} if request_id else None
    return JSONResponse(
        status_code=500,
        content={
            "detail": {"code": "internal_error", "message": INTERNAL_ERROR},
            "request_id": request_id,
        },
        headers=headers,
    )
