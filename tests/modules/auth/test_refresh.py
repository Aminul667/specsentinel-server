"""Refresh-token rotation and reuse detection. Needs Postgres."""

import httpx
import pytest

from app.core.config import settings
from app.main import app
from tests.conftest import UserFactory, login


async def _refresh_with(token: str) -> httpx.Response:
    """POST /refresh from a separate 'device' holding exactly this refresh token."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as other:
        return await other.post("/v1/auth/refresh", headers={"Cookie": f"refreshToken={token}"})


async def test_refresh_rotates_tokens(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    first = client.cookies["refreshToken"]

    response = await client.post("/v1/auth/refresh")
    assert response.status_code == 200
    assert response.json()["email"] == "ann@example.com"
    assert client.cookies["refreshToken"] != first


async def test_parallel_refresh_within_grace_period_is_409(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    first = client.cookies["refreshToken"]
    assert (await client.post("/v1/auth/refresh")).status_code == 200

    # Another tab still sends the old token a moment later
    response = await _refresh_with(first)
    assert response.status_code == 409


async def test_reused_refresh_token_revokes_the_session(
    client: httpx.AsyncClient, make_user: UserFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "REFRESH_REUSE_GRACE_SECONDS", 0)
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    stolen = client.cookies["refreshToken"]
    assert (await client.post("/v1/auth/refresh")).status_code == 200
    current = client.cookies["refreshToken"]

    # Attacker replays the old token → whole session family is revoked
    response = await _refresh_with(stolen)
    assert response.status_code == 401
    # ...so the legitimate user's newer token stops working too
    response = await _refresh_with(current)
    assert response.status_code == 401
    assert 'refreshToken=""' in response.headers.get("set-cookie", "")


async def test_logout_revokes_refresh_token(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    token = client.cookies["refreshToken"]

    assert (await client.post("/v1/auth/logout")).status_code == 204
    assert (await _refresh_with(token)).status_code == 401


async def test_me_restores_missing_session_hint(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    client.cookies.delete("signedIn")

    assert (await client.get("/v1/auth/me")).status_code == 200
    assert client.cookies["signedIn"] == "1"
