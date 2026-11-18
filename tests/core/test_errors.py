"""Error format, middleware and health checks. No database needed."""

from types import SimpleNamespace

import httpx
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.exceptions.db_errors import classify_db_error
from app.modules.auth.router import _safe_next_path  # pyright: ignore[reportPrivateUsage]
from app.shared.pagination import Page, QueryParams


async def test_unknown_route_returns_standard_404(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["message"] == "Route /v1/does-not-exist Not Found"
    assert body["errorSources"][0]["message"] == body["message"]


async def test_validation_error_lists_each_field(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/auth/login", json={"email": "not-an-email"})
    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    paths = {source["path"] for source in body["errorSources"]}
    assert paths == {"email", "password"}


async def test_foreign_origin_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/auth/login",
        json={"email": "a@example.com", "password": "x"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert response.json()["message"] == "Request origin is not allowed."


async def test_frontend_origin_is_allowed(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/auth/login", json={}, headers={"Origin": "http://frontend.test"}
    )
    assert response.status_code == 422  # reached validation, not blocked
    assert response.headers["access-control-allow-origin"] == "http://frontend.test"
    assert response.headers["access-control-allow-credentials"] == "true"


async def test_me_without_token_is_401(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["message"] == "Not authenticated."


async def test_root_says_server_is_running(client: httpx.AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["message"] == "SpecSentinel server is running"
    assert body["timestamp"].endswith("Z")


async def test_health_and_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/health", headers={"X-Request-ID": "abc123"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"] == "abc123"


def test_db_error_classification() -> None:
    unique = IntegrityError("INSERT ...", {}, Exception())
    unique.orig = SimpleNamespace(sqlstate="23505")  # pyright: ignore[reportAttributeAccessIssue]
    info = classify_db_error(unique)
    assert (info.status_code, info.is_operational) == (409, True)

    down = OperationalError("SELECT 1", {}, Exception("connection refused"))
    info = classify_db_error(down)
    assert (info.status_code, info.is_operational) == (503, False)


def test_safe_next_path_blocks_open_redirects() -> None:
    assert _safe_next_path("/specs/123") == "/specs/123"
    assert _safe_next_path("https://evil.example") == "/"
    assert _safe_next_path("//evil.example") == "/"
    assert _safe_next_path("/\\evil.example") == "/"
    assert _safe_next_path(None) == "/"


def test_page_meta() -> None:
    params = QueryParams(page=2, limit=20)
    page = Page[int].create(list(range(20)), total=57, params=params)
    assert page.meta.total_pages == 3
    assert page.model_dump(by_alias=True)["meta"] == {
        "page": 2,
        "limit": 20,
        "total": 57,
        "totalPages": 3,
    }
