"""FastAPI application factory. Run with `uvicorn app.main:app` (see `make api`)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, ClassVar

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute
from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from app import auth as auth_module
from app import identity, signals
from app.db import dispose_engine
from app.decisions import DecisionRefused
from app.errors import DATABASE_ERRORS, database_unavailable, refused
from app.observability import RequestLog, configure_errors, configure_logging, internal_error
from app.providers import fake_stripe
from app.refusals import ActionRefused, BadArgs, CardNotFound, Changed
from app.routes import (
    activity,
    auth,
    billing,
    cards,
    chat,
    connections,
    decisions,
    dev,
    files,
    health,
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
from app.stage import StageError
from app.temporal import SHUTDOWN_DRAIN, Bounded, TemporalClient


def operation_id(route: APIRoute) -> str:
    """Name each operation after its route function (`health`), so generated types stay short."""
    return route.name


class Parley(FastAPI):
    """The app, with models no route returns as JSON (the chat stream's events) added to the
    OpenAPI components, so the web app's generated types include them."""

    extra_schemas: ClassVar[list[type[BaseModel]]] = chat.STREAM_SCHEMAS

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema:
            return self.openapi_schema
        schema = get_openapi(
            title=self.title,
            version=self.version,
            routes=self.routes,
            separate_input_output_schemas=True,
        )
        _, extra = models_json_schema(
            [(m, "serialization") for m in self.extra_schemas],
            ref_template="#/components/schemas/{model}",
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in extra.get("$defs", {}).items():
            components.setdefault(name, definition)
        self.openapi_schema = schema
        return schema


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
        # workflows' own re-reads of Postgres catch up). A request waits at most
        # REQUEST_DEADLINE for its sends and the rest carry on in the background, so a slow
        # Temporal doesn't hold the response. Stopping waits a little for those.
        sender = Bounded(TemporalClient(settings=settings))
        if settings.environment != "test":
            signals.use_client(sender)
        if settings.environment == "production":
            await identity.refuse_without_neon_auth()
        yield
        await sender.drain(SHUTDOWN_DRAIN)
        await dispose_engine()
        await identity.dispose_neon_auth_engine()

    # The schema and its pages list every route, so production serves neither. `make gen-api`
    # calls `app.openapi()` directly (app.openapi_export), which doesn't need them.
    public_docs = settings.environment != "production"
    app = Parley(
        title="Parley",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=operation_id,
        docs_url="/docs" if public_docs else None,
        redoc_url="/redoc" if public_docs else None,
        openapi_url="/openapi.json" if public_docs else None,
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
        allow_headers=["Authorization", "Content-Type", "X-Time-Zone"],
    )

    # Outermost, so every request has its id before anything else runs, and the CORS headers
    # are added inside it.
    app.add_middleware(RequestLog)

    for error in DATABASE_ERRORS:
        app.add_exception_handler(error, database_unavailable)
    app.add_exception_handler(
        CardNotFound, refused(404, "not_found", "That card couldn't be found.")
    )
    app.add_exception_handler(BadArgs, refused(422, "bad_args"))
    app.add_exception_handler(Changed, refused(409, "changed"))
    for refusal in (ActionRefused, StageError, DecisionRefused):
        app.add_exception_handler(refusal, refused(409, "action_refused"))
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
        needs.router,
        decisions.router,
        people.router,
        today.router,
        files.router,
        connections.router,
        never_contact.router,
        activity.router,
        unsubscribe.router,
        billing.router,
        fake_stripe.router,
    ):
        app.include_router(router)
    return app


app = create_app()
