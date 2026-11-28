"""FastAPI application factory. Run with `uvicorn app.main:app` (see `make api`)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.db import dispose_engine
from app.errors import DATABASE_DOWN, database_unavailable
from app.routes import auth, dev, health, searches
from app.routes import settings as settings_routes
from app.settings import get_settings


def operation_id(route: APIRoute) -> str:
    """Name each operation after its route function (`health`), so generated types stay short."""
    return route.name


def create_app() -> FastAPI:
    settings = get_settings()

    # Refuse to boot on development secrets rather than serve something that looks healthy.
    problems = settings.production_errors()
    if problems:
        listed = "\n  - ".join(problems)
        raise RuntimeError(f"Parley can't start in production with these settings:\n  - {listed}")

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await dispose_engine()

    app = FastAPI(
        title="Parley",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=operation_id,
    )

    # In development the web app proxies /api through Vite, so requests are same-origin. This
    # covers a web app served from its own origin. Auth is a bearer header, not a cookie, so
    # credentials stay off and only the web origin may read responses.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.app_url],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    for error in DATABASE_DOWN:
        app.add_exception_handler(error, database_unavailable)

    for router in (
        health.router,
        auth.router,
        dev.router,
        settings_routes.router,
        searches.router,
    ):
        app.include_router(router)
    return app


app = create_app()
