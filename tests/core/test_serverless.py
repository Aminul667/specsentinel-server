"""Settings for serverless hosting (Vercel): a transaction pooler in front of the database, and
the visitor's IP from X-Forwarded-For. Off by default. See docs/deployment.md."""

import httpx
import pytest
from fastapi import Request
from sqlalchemy.pool import NullPool

from app.core.config import asyncpg_url, settings
from app.core.database import engine_options
from app.main import create_app


def test_behind_a_pooler_there_is_no_pool_or_statement_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATABASE_POOLER", True)
    options = engine_options()
    assert options["poolclass"] is NullPool
    connect = options["connect_args"]
    assert (connect["statement_cache_size"], connect["prepared_statement_cache_size"]) == (0, 0)
    # Each prepared statement gets its own name, so another connection's never clashes
    assert connect["prepared_statement_name_func"]() != connect["prepared_statement_name_func"]()


def test_normally_the_app_keeps_its_own_checked_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATABASE_POOLER", False)
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert engine_options() == {"pool_pre_ping": True}


async def _client_ip(trust: bool, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", trust)
    app = create_app()

    @app.get("/test-ip")
    async def client_ip(request: Request) -> str:  # pyright: ignore[reportUnusedFunction]
        return request.client.host if request.client else ""

    transport = httpx.ASGITransport(app=app, client=("10.0.0.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/test-ip", headers={"X-Forwarded-For": "203.0.113.7"})
    return response.json()


async def test_the_visitors_ip_comes_from_the_platform_only_when_trusted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await _client_ip(True, monkeypatch) == "203.0.113.7"
    # Otherwise a header anyone can send is ignored
    assert await _client_ip(False, monkeypatch) == "10.0.0.1"


def test_a_hosts_database_address_works_as_pasted() -> None:
    neon = "postgresql://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require&channel_binding=require"
    assert asyncpg_url(neon) == "postgresql+asyncpg://u:p@ep-x-pooler.neon.tech/neondb?ssl=require"
    assert asyncpg_url("postgres://u:p@h/db").startswith("postgresql+asyncpg://")
    # Already right (the local one): unchanged
    local = "postgresql+asyncpg://specsentinel:pw@localhost:5432/specsentinel"
    assert asyncpg_url(local) == local
