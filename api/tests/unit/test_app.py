import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app import main, openapi_export
from app.settings import get_settings
from tests.helpers import production


def test_create_app_refuses_unsafe_production_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        main.create_app()


async def test_cors_allows_the_web_app_with_a_bearer_header() -> None:
    app = main.create_app()
    origin = get_settings().app_url
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.options(
            "/api/me",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin
    assert "authorization" in r.headers["access-control-allow-headers"].lower()
    # The session cookie never travels cross-origin, so nothing is sent with credentials.
    assert "access-control-allow-credentials" not in r.headers


async def test_cors_preflight_from_another_origin_is_refused() -> None:
    app = main.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.options(
            "/api/me",
            headers={
                "Origin": "https://elsewhere.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers


async def test_cors_ignores_other_origins() -> None:
    app = main.create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/health", headers={"Origin": "https://elsewhere.example"})
    assert "access-control-allow-origin" not in r.headers


def test_openapi_export_lists_the_health_route() -> None:
    rendered = openapi_export.render()
    assert '"/api/health"' in rendered
    assert rendered.endswith("\n")


def test_operation_ids_are_route_function_names() -> None:
    schema = main.create_app().openapi()
    assert schema["paths"]["/api/health"]["get"]["operationId"] == "health"


async def test_production_serves_no_api_docs_or_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    async def pages(app: FastAPI) -> list[int]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return [(await c.get(p)).status_code for p in ("/docs", "/redoc", "/openapi.json")]

    assert await pages(main.create_app()) == [200, 200, 200]
    monkeypatch.setattr(main, "get_settings", production)
    assert await pages(main.create_app()) == [404, 404, 404]
    assert "/api/health" in main.create_app().openapi()["paths"]
