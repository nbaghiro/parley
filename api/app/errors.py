"""Error responses the web app can show as they are.

Every error the API raises on purpose has `detail: {code, message}`. `code` is stable and is
what the web app branches on; `message` is written for the recruiter and can be shown directly.
Request validation errors keep FastAPI's standard 422 shape.

The domain's refusals (`app.refusals`, a stage move `set_stage` refuses, an answer that doesn't
fit a decision) answer the same way from every route, through the handlers `main.py` registers
from `refused`; a route catches one itself only to answer with a different code or message.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from asyncpg.exceptions import PostgresConnectionError
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.observability import internal_error, safe_path

_DRIVER = ("asyncpg", "sqlalchemy")


def _from_the_driver(e: BaseException) -> bool:
    tb = e.__traceback__
    while tb is not None:
        if str(tb.tb_frame.f_globals.get("__name__", "")).startswith(_DRIVER):
            return True
        tb = tb.tb_next
    return False


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorBody(BaseModel):
    detail: ErrorDetail


def problem(
    status: int, code: str, message: str, *, headers: dict[str, str] | None = None
) -> HTTPException:
    return HTTPException(
        status_code=status, detail={"code": code, "message": message}, headers=headers
    )


def not_found(what: str = "That item") -> HTTPException:
    """The answer for a row that doesn't exist and for one that belongs to someone else, so ids
    from another recruiter reveal nothing."""
    return problem(404, "not_found", f"{what} couldn't be found.")


Responses = dict[int | str, dict[str, Any]]


def errors(*codes: int) -> Responses:
    """OpenAPI `responses` entries for the error codes a route can answer with."""
    return {code: {"model": ErrorBody} for code in codes}


UNAUTHENTICATED: Responses = {401: {"model": ErrorBody, "description": "Not signed in"}}

Handler = Callable[[Request, Exception], Awaitable[JSONResponse]]


def refused(status: int, code: str, message: str | None = None) -> Handler:
    """An exception handler answering `{code, message}`: `message`, or the exception's own."""

    async def handle(_: Request, e: Exception) -> JSONResponse:
        detail = {"code": code, "message": message or str(e)}
        return JSONResponse(status_code=status, content={"detail": detail})

    return handle


# The database errors `database_unavailable` answers. Postgres down or not answering: an
# OSError raised inside the driver (asyncpg raises a refused connection, an unreachable or
# unresolvable host and a connect timeout straight through SQLAlchemy), a pool timeout, or
# SQLAlchemy's wrappers for the driver's connection errors. An OSError from anywhere else, such
# as a full disk or a file it may not read, is an ordinary 500. Any other driver error is
# registered too, for the one kind that isn't a 500 (`COLLIDED`).
DATABASE_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    PostgresConnectionError,
    OperationalError,
    InterfaceError,
    PoolTimeout,
    DBAPIError,
)

DATABASE_UNAVAILABLE = "Parley can't reach its database right now. Try again in a minute."

# Postgres rolled the transaction back because it collided with another one at the same moment
# (a deadlock, or a serialization failure). Nothing was changed, and doing it again works.
COLLIDED = frozenset({"40P01", "40001"})
TRY_AGAIN = "Something else changed this at the same moment, so nothing was changed. Try again."


def collided(e: BaseException) -> bool:
    return isinstance(e, DBAPIError) and getattr(e.orig, "sqlstate", None) in COLLIDED


async def database_unavailable(request: Request, e: Exception) -> JSONResponse:
    """A 503 with the usual `{code, message}` body instead of an unhandled 500, so the web app
    can tell "the server is down" from "you're signed out". Logged as a warning, so an outage
    shows in the logs without a traceback per request. A collision answers 409 `try_again`. An
    OSError that didn't come from the database, and any other driver error, goes to
    `internal_error`."""
    if collided(e):
        logging.getLogger("parley.errors").warning(
            "a transaction collided with another on %s %s",
            request.method,
            safe_path(request.url.path),
        )
        return JSONResponse(
            status_code=409, content={"detail": {"code": "try_again", "message": TRY_AGAIN}}
        )
    if isinstance(e, OSError) and not _from_the_driver(e):
        return await internal_error(request, e)
    if isinstance(e, DBAPIError) and not isinstance(e, (OperationalError, InterfaceError)):
        return await internal_error(request, e)
    logging.getLogger("parley.errors").warning(
        "the database is unreachable on %s %s: %s",
        request.method,
        safe_path(request.url.path),
        type(e).__name__,
    )
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "database_unavailable", "message": DATABASE_UNAVAILABLE}},
        headers={"Retry-After": "30"},
    )
