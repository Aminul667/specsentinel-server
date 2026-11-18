"""User endpoints and platform permissions. Needs Postgres."""

import httpx

from app.shared.enums import PlatformRole
from tests.conftest import UserFactory, login


async def test_update_my_name(client: httpx.AsyncClient, make_user: UserFactory) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")

    response = await client.patch("/v1/users/me", json={"name": "  Ann Renamed  "})
    assert response.status_code == 200
    assert response.json()["name"] == "Ann Renamed"


async def test_listing_users_requires_admin(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("ann@example.com")
    await login(client, "ann@example.com")
    assert (await client.get("/v1/users")).status_code == 403


async def test_admin_can_search_and_paginate_users(
    client: httpx.AsyncClient, make_user: UserFactory
) -> None:
    await make_user("admin@example.com", role=PlatformRole.ADMIN, name="Admin")
    await make_user("ann@example.com", name="Ann")
    await make_user("ben@example.com", name="Ben")
    await login(client, "admin@example.com")

    response = await client.get("/v1/users", params={"searchTerm": "ann"})
    assert response.status_code == 200
    body = response.json()
    assert [user["email"] for user in body["data"]] == ["ann@example.com"]
    assert body["meta"] == {"page": 1, "limit": 20, "total": 1, "totalPages": 1}

    response = await client.get(
        "/v1/users", params={"limit": 2, "sortBy": "name", "sortOrder": "asc"}
    )
    body = response.json()
    assert [user["name"] for user in body["data"]] == ["Admin", "Ann"]
    assert body["meta"]["totalPages"] == 2

    response = await client.get("/v1/users", params={"sortBy": "passwordHash"})
    assert response.status_code == 400
