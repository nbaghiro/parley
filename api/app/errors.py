"""Error responses the web app can show as they are.

Every error the API raises on purpose has `detail: {code, message}`. `code` is stable and is
what the web app branches on; `message` is written for the recruiter and can be shown directly.
Request validation errors keep FastAPI's standard 422 shape.
"""

from typing import Any

from asyncpg.exceptions import PostgresConnectionError
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout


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


# What a request sees when Postgres is down or not answering: a refused or dropped connection
# (asyncpg raises OSError subclasses straight through SQLAlchemy on connect), a pool timeout, or
# SQLAlchemy's wrappers for the driver's connection errors.
DATABASE_DOWN: tuple[type[Exception], ...] = (
    OSError,
    PostgresConnectionError,
    OperationalError,
    InterfaceError,
    PoolTimeout,
)

DATABASE_UNAVAILABLE = "Parley can't reach its database right now. Try again in a minute."


async def database_unavailable(_: Request, __: Exception) -> JSONResponse:
    """A 503 with the usual `{code, message}` body instead of an unhandled 500, so the web app
    can tell "the server is down" from "you're signed out"."""
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "database_unavailable", "message": DATABASE_UNAVAILABLE}},
        headers={"Retry-After": "30"},
    )
