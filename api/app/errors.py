"""Error responses the web app can show as they are.

Every error the API raises on purpose has `detail: {code, message}`. `code` is stable and is
what the web app branches on; `message` is written for the recruiter and can be shown directly.
Request validation errors keep FastAPI's standard 422 shape.
"""

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel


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
