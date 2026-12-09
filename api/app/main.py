"""FastAPI application factory. Run with `uvicorn app.main:app` (see `make api`)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from app import auth as auth_module
from app import identity
from app.db import dispose_engine
from app.errors import DATABASE_DOWN, database_unavailable
from app.observability import RequestLog, configure_errors, configure_logging, internal_error
from app.routes import (
    act,
    activity,
    auth,
    cards,
    chat,
    connections,
    decisions,
    dev,
    files,
    health,
    invites,
    messages,
    needs,
    never_contact,
    people,
    searches,
    today,
    unsubscribe,
)
from app.routes import settings as settings_routes
from app.settings import get_settings


def operation_id(route: APIRoute) -> str:
    """Name each operation after its route function (`health`), so generated types stay short."""
    return route.name


def with_schemas(app: FastAPI, models: list[type[BaseModel]]) -> None:
    """Add models no route returns as JSON (the chat stream's events) to the OpenAPI
    components, so the web app's generated types include them."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            routes=app.routes,
            separate_input_output_schemas=True,
        )
        _, extra = models_json_schema(
            [(m, "serialization") for m in models], ref_template="#/components/schemas/{model}"
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in extra.get("$defs", {}).items():
            components.setdefault(name, definition)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def create_app() -> FastAPI:
    settings = get_settings()

    configure_logging("api", settings)
    # Refuse to boot on development secrets rather than serve something that looks healthy.
    settings.refuse_unsafe("API")
    configure_errors("api", settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Signals to workflows go to Temporal; the client connects on first use, so the API
        # starts even while Temporal is down (signals are then logged and dropped, and the
        # workflows' own re-reads of Postgres catch up).
        if settings.environment != "test":
            from app import signals
            from app.temporal import TemporalClient

            signals.use_client(TemporalClient(settings=settings))
        yield
        await dispose_engine()
        await identity.dispose_neon_auth_engine()

    app = FastAPI(
        title="Parley",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=operation_id,
    )

    # The CSRF check for requests carrying the session cookie, and the cookie's Set-Cookie
    # (app.auth.SessionCookies). Inside CORS, so a refusal still carries its headers.
    app.add_middleware(auth_module.SessionCookies)

    # The browser reaches the API on its own origin (Vite's proxy locally, a rewrite of /api/*
    # when hosted), so the session cookie never travels cross-origin and credentials stay off.
    # This only lets the web origin read responses to the development bearer header.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.app_url],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # Outermost, so every request has its id before anything else runs, and the CORS headers
    # are added inside it.
    app.add_middleware(RequestLog)

    for error in DATABASE_DOWN:
        app.add_exception_handler(error, database_unavailable)
    app.add_exception_handler(Exception, internal_error)

    for router in (
        health.router,
        auth.router,
        dev.router,
        settings_routes.router,
        searches.router,
        chat.router,
        messages.router,
        cards.router,
        act.router,
        needs.router,
        decisions.router,
        people.router,
        today.router,
        files.router,
        connections.router,
        never_contact.router,
        activity.router,
        unsubscribe.router,
        invites.router,
    ):
        app.include_router(router)
    with_schemas(app, chat.STREAM_SCHEMAS)
    return app


app = create_app()
